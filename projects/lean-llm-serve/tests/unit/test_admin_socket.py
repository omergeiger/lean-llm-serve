"""Admin Unix socket (T32, S17): mode 0600, owner check, fixed audited commands, `lls engine`/`lls budget set`."""

import asyncio
import io
import json
import os
import socket
import stat
import tempfile
import threading

import pytest

from conftest import BASE_ENV, run
from lean_llm_serve import admin_socket
from lean_llm_serve.admin_socket import AdminUnavailable, call, serve
from lean_llm_serve.cli import main
from lean_llm_serve.errors import ApiError
from lean_llm_serve.store import Store


@pytest.fixture
def sockdir():
    with tempfile.TemporaryDirectory(dir="/tmp", prefix="lls") as d:  # AF_UNIX paths are short on macOS
        yield d


class Rig:
    def __init__(self, path, **kw):
        self.path, self.calls, self.audit_rows = path, [], []

        async def status():
            self.calls.append("status")
            return {"state": "asleep"}

        async def wake():
            self.calls.append("wake")
            raise ApiError("budget_cap_reached", "cap", retry_after_s=60)

        async def boom():
            raise RuntimeError("secret detail must not leak")

        self.handlers = {"engine_status": status, "engine_wake": wake, "engine_sleep": boom}
        self.kw = kw

    async def start(self):
        return await serve(self.path, self.handlers, lambda a, d: self.audit_rows.append((a, d)), **self.kw)


def test_socket_is_mode_0600_owned_by_the_service_user_and_removed_stale_files_are_replaced(sockdir):
    async def go():
        path = os.path.join(sockdir, "admin.sock")
        open(path, "w").close()  # a plain file in the way is never replaced
        with pytest.raises(OSError):
            await Rig(path).start()
        os.unlink(path)
        stale = socket.socket(socket.AF_UNIX)
        stale.bind(path)
        stale.close()  # dead process: the file stays behind
        srv = await Rig(path).start()
        st = os.lstat(path)
        assert stat.S_ISSOCK(st.st_mode) and stat.S_IMODE(st.st_mode) == 0o600 and st.st_uid == os.geteuid()
        with pytest.raises(OSError):  # a live server is never taken over
            await Rig(path).start()
        srv.close()

    run(go())


def test_a_missing_data_dir_is_created_private_before_the_socket_is_bound(sockdir):
    async def go():
        path = os.path.join(sockdir, "data", "admin.sock")  # DATA_DIR not created yet (AUTH_MODE=test keeps the DB in memory)
        srv = await Rig(path).start()
        try:
            assert stat.S_ISSOCK(os.lstat(path).st_mode)
            assert stat.S_IMODE(os.stat(os.path.dirname(path)).st_mode) == 0o700
        finally:
            srv.close()
            await srv.wait_closed()

    run(go())


def test_commands_are_answered_one_json_line_and_each_is_audited_with_its_outcome(sockdir):
    async def go():
        r = Rig(os.path.join(sockdir, "a.sock"))
        srv = await r.start()
        ok = await asyncio.to_thread(call, r.path, "engine_status")
        assert ok == {"ok": True, "state": "asleep"}
        refused = await asyncio.to_thread(call, r.path, "engine_wake")
        assert refused["ok"] is False and refused["error"] == "budget_cap_reached" and refused["retry_after_s"] == 60
        crashed = await asyncio.to_thread(call, r.path, "engine_sleep")
        assert crashed == {"ok": False, "error": "internal_error"}  # no exception text on the wire
        assert r.audit_rows == [
            ("engine_status", "ok"),
            ("engine_wake", "error=budget_cap_reached"),
            ("engine_sleep", "error=RuntimeError"),
        ]
        srv.close()

    run(go())


def raw(path, data: bytes) -> bytes:
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(5)
        s.connect(path)
        s.sendall(data)
        return s.recv(4096)


def test_unknown_commands_arguments_and_malformed_lines_run_nothing_and_are_not_audited(sockdir):
    async def go():
        r = Rig(os.path.join(sockdir, "a.sock"))
        srv = await r.start()
        for data in (
            b'{"cmd":"rm_rf"}\n',
            b'{"cmd":"engine_status","arg":"x"}\n',
            b'["engine_status"]\n',
            b"nope\n",
            b'{"cmd":"engine_status"' + b" " * 2000 + b"}\n",
        ):
            reply = json.loads(await asyncio.to_thread(raw, r.path, data))
            assert reply["ok"] is False and reply["error"] in ("unknown_command", "bad_request"), data[:30]
        assert r.calls == [] and r.audit_rows == []
        srv.close()

    run(go())


def test_a_connection_from_another_user_is_refused_before_anything_is_read_or_run(sockdir):
    async def go():
        r = Rig(os.path.join(sockdir, "a.sock"), allowed_uids={os.geteuid() + 1})
        srv = await r.start()
        reply = await asyncio.to_thread(call, r.path, "engine_status")
        assert reply == {"ok": False, "error": "forbidden"} and r.calls == [] and r.audit_rows == []
        srv.close()

    run(go())


def test_unreadable_peer_credentials_fail_closed(sockdir, monkeypatch):
    async def go():
        monkeypatch.setattr(admin_socket, "peer_uid", lambda s: None)
        r = Rig(os.path.join(sockdir, "a.sock"))
        srv = await r.start()
        assert (await asyncio.to_thread(call, r.path, "engine_status"))["error"] == "forbidden"
        srv.close()

    run(go())


def test_peer_uid_reports_the_real_uid():
    a, b = socket.socketpair(socket.AF_UNIX)
    assert admin_socket.peer_uid(a) == os.geteuid() == admin_socket.peer_uid(b)
    a.close()
    b.close()


def test_the_client_refuses_a_socket_it_does_not_own_or_that_is_not_a_socket(sockdir, monkeypatch):
    async def go():
        r = Rig(os.path.join(sockdir, "a.sock"))
        srv = await r.start()
        monkeypatch.setattr(admin_socket.os, "geteuid", lambda: os.getuid() + 1)  # pretend the file belongs to someone else
        with pytest.raises(AdminUnavailable, match="not a socket owned by you"):
            await asyncio.to_thread(call, r.path, "engine_status")
        srv.close()

    run(go())
    plain = os.path.join(sockdir, "plain")
    open(plain, "w").close()
    with pytest.raises(AdminUnavailable):
        call(plain, "engine_status")
    with pytest.raises(AdminUnavailable, match="is the service running"):
        call(os.path.join(sockdir, "missing.sock"), "engine_status")


# -- CLI --------------------------------------------------------------------------------------


def cli(argv, data_dir):
    out, err = io.StringIO(), io.StringIO()
    code = main(argv, env={**BASE_ENV, "AUTH_MODE": "keys", "DATA_DIR": data_dir, "BUDGET_MONTHLY_USD": "20"}, out=out, err=err)
    return code, out.getvalue(), err.getvalue()


class Serving:
    """Run the admin server on a background loop so the sync CLI can talk to it."""

    def __init__(self, path, handlers):
        self.path, self.handlers, self.rows = path, handlers, []

    def __enter__(self):
        ready = threading.Event()

        def run_loop():
            async def main_():
                self.srv = await serve(self.path, self.handlers, lambda a, d: self.rows.append((a, d)))
                self.stop = asyncio.Event()
                ready.set()
                await self.stop.wait()

            self.loop = asyncio.new_event_loop()
            self.loop.run_until_complete(main_())

        self.t = threading.Thread(target=run_loop, daemon=True)
        self.t.start()
        ready.wait(5)
        return self

    def __exit__(self, *exc):
        self.loop.call_soon_threadsafe(self.stop.set)
        self.t.join(5)


def test_lls_engine_without_a_running_service_fails_clearly(sockdir):
    code, _, err = cli(["engine", "status"], sockdir)
    assert code == 1 and "is the service running" in err


def test_lls_engine_commands_go_through_the_socket_and_refusals_exit_1(sockdir):
    async def status():
        return {"state": "ready", "uptime_s": 5}

    async def wake():
        raise ApiError("budget_cap_reached", "the monthly GPU budget is used up", retry_after_s=99)

    async def sleep():
        return {"state": "asleep"}

    with Serving(os.path.join(sockdir, "admin.sock"), {"engine_status": status, "engine_wake": wake, "engine_sleep": sleep}) as s:
        code, out, _ = cli(["engine", "status"], sockdir)
        assert code == 0 and json.loads(out) == {"state": "ready", "uptime_s": 5}
        code, _, err = cli(["engine", "wake"], sockdir)
        assert code == 1 and "budget_cap_reached" in err and "used up" in err
        assert cli(["engine", "sleep"], sockdir)[0] == 0
    assert s.rows == [("engine_status", "ok"), ("engine_wake", "error=budget_cap_reached"), ("engine_sleep", "ok")]


def test_lls_budget_show_and_set_with_audit_and_reload_of_the_running_service(sockdir):
    code, out, _ = cli(["budget", "show", "--json"], sockdir)
    snap = json.loads(out)
    assert code == 0 and snap["budget_usd"] == 20.0 and snap["stage"] == 0 and snap["estimate_usd"] == 1.75
    assert cli(["budget", "show"], sockdir)[0] == 0

    code, out, err = cli(["budget", "set", "30"], sockdir)  # no service: still applied, with a note
    assert code == 0 and "20 -> 30" in out and "is the service running" in err

    async def reload():
        return {"stage": 0, "capped": False}

    with Serving(os.path.join(sockdir, "admin.sock"), {"budget_reload": reload}) as s:
        code, out, _ = cli(["budget", "set", "25.5"], sockdir)
        assert code == 0 and "30 -> 25.5" in out and "service re-evaluated" in out
    assert s.rows == [("budget_reload", "ok")]
    assert json.loads(cli(["budget", "show", "--json"], sockdir)[1])["budget_usd"] == 25.5

    store = Store.open(os.path.join(sockdir, "lls.db"))
    rows = store.conn.execute("SELECT actor, action, detail FROM audit ORDER BY id").fetchall()
    assert [(r["actor"], r["action"]) for r in rows] == [("cli", "budget_set")] * 2
    assert rows[1]["detail"].endswith("old=30 new=25.5")
    store.close()


@pytest.mark.parametrize("bad", ["0", "-5", "nan", "inf", "1e12"])
def test_lls_budget_set_rejects_bad_values(sockdir, bad):
    code, _, err = cli(["budget", "set", bad], sockdir)
    assert code == 1 and "budget must be" in err
