"""Step 7: `lls content get|purge` (FR-24). Runs against a file store like the other CLI tests."""

import datetime
import io
import json

import pytest

from conftest import BASE_ENV
from lean_llm_serve import cli
from lean_llm_serve.store import Store

CID1, CID2 = "chatcmpl-" + "a" * 24, "chatcmpl-" + "b" * 24
T1 = int(datetime.datetime(2026, 11, 1, 12, tzinfo=datetime.UTC).timestamp())
T2 = T1 + 10 * 86400


@pytest.fixture
def env(tmp_path):
    e = {**BASE_ENV, "AUTH_MODE": "keys", "DATA_DIR": str(tmp_path)}
    s = Store.open(tmp_path / "lls.db")
    for rid, ts, key, cid in ((1, T1, "key-a", CID1), (2, T2, "key-b", CID2)):
        s.conn.execute(
            "INSERT INTO content VALUES (?, ?, ?, ?, ?, ?)",
            (rid, ts, key, cid, json.dumps([{"role": "user", "content": f"q{rid}"}]), f"answer{rid}"),
        )
    s.close()
    return e


def lls(env, *argv):
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(list(argv), env=env, out=out, err=err)
    return code, out.getvalue(), err.getvalue()


def db(env):
    return Store.open(env["DATA_DIR"] + "/lls.db")


def audit(env):
    s = db(env)
    rows = [tuple(r) for r in s.conn.execute("SELECT actor, action, detail FROM audit ORDER BY id")]
    s.close()
    return rows


@pytest.mark.parametrize("ident", ["1", CID1])
def test_get_by_either_id_form_returns_only_that_row(env, ident):
    code, out, _ = lls(env, "content", "get", ident)
    row = json.loads(out)
    assert code == 0 and out.count("\n") == 1
    assert row == {
        "request_id": 1,
        "response_id": CID1,
        "ts": "2026-11-01T12:00:00+00:00",
        "key_id": "key-a",
        "messages": [{"role": "user", "content": "q1"}],
        "completion": "answer1",
    }


@pytest.mark.parametrize("ident", ["99", "chatcmpl-" + "c" * 24])
def test_get_not_found_exits_1(env, ident):
    code, out, err = lls(env, "content", "get", ident)
    assert (code, out) == (1, "") and "not found" in err


@pytest.mark.parametrize("ident", ["abc", "chatcmpl-xyz", "1; DROP TABLE content", "chatcmpl-" + "A" * 24])
def test_get_rejects_malformed_ids(env, ident):
    code, _, err = lls(env, "content", "get", ident)
    assert code == 1 and "id must be" in err


def test_get_by_range_orders_by_ts_and_until_is_exclusive(env):
    code, out, _ = lls(env, "content", "get", "--since", "2026-11-01", "--until", "2026-11-12")
    assert [json.loads(x)["request_id"] for x in out.splitlines()] == [1, 2]
    _, out, _ = lls(env, "content", "get", "--since", "2026-11-01T12:00:00", "--until", "2026-11-11T12:00:00")
    assert [json.loads(x)["request_id"] for x in out.splitlines()] == [1]  # T2 is exactly the exclusive end


def test_range_over_31_days_or_incomplete_is_refused(env):
    code, _, err = lls(env, "content", "get", "--since", "2026-10-01", "--until", "2026-11-02")
    assert code == 1 and "31 days" in err
    assert lls(env, "content", "get", "--since", "2026-11-01")[0] == 1
    assert lls(env, "content", "get")[0] == 1
    assert lls(env, "content", "get", "--since", "nope", "--until", "2026-11-02")[0] == 1
    assert lls(env, "content", "get", "1", "--since", "2026-11-01", "--until", "2026-11-02")[0] == 1


def test_purge_by_id_deletes_one_row_and_audits_without_content(env):
    code, out, _ = lls(env, "content", "purge", CID1)
    assert (code, out.strip()) == (0, "1")
    s = db(env)
    assert [r[0] for r in s.conn.execute("SELECT request_id FROM content")] == [2]
    s.close()
    assert audit(env) == [("cli", "content_purge", f"id={CID1} rows=1")]
    assert lls(env, "content", "purge", CID1)[1].strip() == "0"


def test_purge_before_deletes_older_rows(env):
    code, out, _ = lls(env, "content", "purge", "--before", "2026-11-05")
    assert (code, out.strip()) == (0, "1")
    s = db(env)
    assert [r[0] for r in s.conn.execute("SELECT request_id FROM content")] == [2]
    s.close()
    assert audit(env)[0][1:] == ("content_purge", "before=2026-11-05 rows=1")


def test_purge_needs_exactly_one_selector(env):
    assert lls(env, "content", "purge")[0] == 1
    assert lls(env, "content", "purge", "1", "--before", "2026-11-05")[0] == 1


def test_get_writes_an_audit_row_without_content(env):
    lls(env, "content", "get", "2")
    lls(env, "content", "get", "--since", "2026-11-01", "--until", "2026-11-12")
    rows = audit(env)
    assert [r[1] for r in rows] == ["content_get", "content_get"]
    assert rows[0][2] == "id=2 rows=1" and rows[1][2].endswith("rows=2")
    assert not any("answer" in " ".join(r) for r in rows)
