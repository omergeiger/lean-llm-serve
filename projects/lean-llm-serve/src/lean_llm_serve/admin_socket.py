"""Local admin channel (design 2 `cli`, T32, S17): a Unix socket at DATA_DIR/admin.sock, never TCP.

- stdlib asyncio, no dependency. Mode 0600, bound under a 0177 umask so it is never wider, even briefly.
- Every connection is checked with the kernel's peer credentials: only the service's own user (or root)
  is served. If the credentials cannot be read the connection is refused (fail closed).
- Line-delimited JSON: one request line `{"cmd": "<name>"}`, one response line, then close. The command set
  is fixed (COMMANDS); there are no arguments, so nothing from a caller reaches the host API (S19).
- Every command writes one `audit` row (action = the command, detail = outcome).

The client half (`call`) is used by `lls engine ...` and `lls budget set`.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import socket
import stat
import struct
import sys
from collections.abc import Awaitable, Callable, Collection, Mapping
from typing import Any

from .errors import ApiError

log = logging.getLogger("lean_llm_serve.admin")

COMMANDS = ("engine_wake", "engine_sleep", "engine_status", "budget_reload", "alerts_test")
MAX_LINE = 1024
READ_TIMEOUT_S = 5.0
Handler = Callable[[], Awaitable[dict[str, Any]]]


def peer_uid(sock: socket.socket) -> int | None:
    """uid of the process on the other end of a Unix socket, or None when the platform cannot say."""
    try:
        if sys.platform == "darwin":  # LOCAL_PEERCRED -> struct xucred {u_int version; uid_t uid; ...} (76 bytes)
            return struct.unpack_from("=II", sock.getsockopt(0, 1, 76))[1]
        return struct.unpack("3i", sock.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i")))[1]
    except (OSError, struct.error, AttributeError):
        return None


def commands(host: Any, budget: Any, alerts: Any = None) -> dict[str, Handler]:
    """The fixed command table. Power actions go through the live controller (single-flight, budget check)."""

    async def engine_wake() -> dict[str, Any]:
        host.wake()  # budget_cap_reached at the cap: raising the cap is the only way to wake (S17)
        return host.status()

    async def engine_sleep() -> dict[str, Any]:
        await host.sleep("cli")
        return host.status()

    async def engine_status() -> dict[str, Any]:
        return {**host.status(), "budget": budget.snapshot().as_dict()}

    async def budget_reload() -> dict[str, Any]:
        return budget.evaluate().as_dict()

    async def alerts_test() -> dict[str, Any]:
        return await alerts.send_test()  # {"sent": bool, "error"?: class name}; never the address or a server reply

    table = {
        "engine_wake": engine_wake,
        "engine_sleep": engine_sleep,
        "engine_status": engine_status,
        "budget_reload": budget_reload,
    }
    if alerts is not None:
        table["alerts_test"] = alerts_test
    return table


def _bind(path: str) -> socket.socket:
    # DATA_DIR may not exist yet: AUTH_MODE=test keeps the DB in memory and never creates it
    os.makedirs(os.path.dirname(path) or ".", mode=0o700, exist_ok=True)
    if os.path.lexists(path):
        if not stat.S_ISSOCK(os.lstat(path).st_mode):
            raise OSError("admin socket path exists and is not a socket")
        probe = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        probe.settimeout(1)
        try:
            probe.connect(path)
        except OSError:
            os.unlink(path)  # stale file from a dead process
        else:
            raise OSError("another process is serving the admin socket")
        finally:
            probe.close()
    sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    old = os.umask(0o177)
    try:
        sock.bind(path)
    finally:
        os.umask(old)
    os.chmod(path, 0o600)
    sock.setblocking(False)
    return sock


async def serve(
    path: str,
    handlers: Mapping[str, Handler],
    audit: Callable[[str, str], None],
    allowed_uids: Collection[int] | None = None,
) -> asyncio.AbstractServer:
    """Start listening. Raises OSError if the socket cannot be created safely."""
    allowed = set(allowed_uids) if allowed_uids is not None else {os.geteuid(), 0}

    async def reply(writer: asyncio.StreamWriter, obj: dict[str, Any]) -> None:
        writer.write(json.dumps(obj, separators=(",", ":")).encode() + b"\n")
        await writer.drain()

    async def handle(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        try:
            if peer_uid(writer.get_extra_info("socket")) not in allowed:
                log.warning("admin_connection_refused")
                await reply(writer, {"ok": False, "error": "forbidden"})
                return
            try:
                line = await asyncio.wait_for(reader.readline(), READ_TIMEOUT_S)
            except (TimeoutError, ValueError):  # no line in time, or longer than MAX_LINE
                await reply(writer, {"ok": False, "error": "bad_request"})
                return
            if not line:
                return
            try:
                req = json.loads(line)
            except ValueError:
                req = None
            name = req.get("cmd") if isinstance(req, dict) and set(req) == {"cmd"} else None
            if name not in handlers:
                await reply(writer, {"ok": False, "error": "unknown_command"})
                return
            outcome = "aborted"
            try:
                result = await handlers[name]()
                outcome = "ok"
                await reply(writer, {"ok": True, **result})
            except ApiError as exc:
                outcome = f"error={exc.code}"
                await reply(writer, {"ok": False, "error": exc.code, "message": exc.message, "retry_after_s": exc.retry_after_s})
            except Exception as exc:
                outcome = f"error={type(exc).__name__}"
                await reply(writer, {"ok": False, "error": "internal_error"})
            finally:
                with contextlib.suppress(Exception):
                    audit(name, outcome)
        except (ConnectionError, OSError):
            pass
        finally:
            writer.close()

    return await asyncio.start_unix_server(handle, sock=_bind(path), limit=MAX_LINE)


class AdminUnavailable(Exception):
    """No usable admin socket (service not running, or the socket is not ours)."""


def call(path: str, cmd: str, timeout: float = 330.0) -> dict[str, Any]:
    """Client: send one command, return the response object. Refuses a socket owned by someone else."""
    try:
        st = os.lstat(path)
    except OSError:
        raise AdminUnavailable(f"no admin socket at {path}: is the service running?") from None
    if not stat.S_ISSOCK(st.st_mode) or st.st_uid not in (os.geteuid(), 0):
        raise AdminUnavailable("admin socket is not a socket owned by you")
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        try:
            s.connect(path)
            s.sendall(json.dumps({"cmd": cmd}).encode() + b"\n")
            buf = b""
            while not buf.endswith(b"\n") and len(buf) < 65536:
                chunk = s.recv(4096)
                if not chunk:
                    break
                buf += chunk
        except OSError as exc:
            raise AdminUnavailable(f"admin socket error: {type(exc).__name__}") from None
    try:
        return json.loads(buf)
    except ValueError:
        raise AdminUnavailable("bad reply from the admin socket") from None
