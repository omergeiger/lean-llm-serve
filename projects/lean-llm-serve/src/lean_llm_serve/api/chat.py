"""POST /v1/chat/completions, JSON and SSE, through the scheduler (FR-1, FR-5, FR-13..18)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import secrets
import time
from collections.abc import AsyncIterator
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse

from .. import deps
from ..engine.base import Usage
from ..errors import ApiError
from ..validate import parse_chat_request

_DONE = b"data: [DONE]\n\n"


def _usage_dict(u: Usage) -> dict[str, int]:
    return {"prompt_tokens": u.prompt_tokens, "completion_tokens": u.completion_tokens, "total_tokens": u.total_tokens}


def _sse(obj: dict) -> bytes:
    return b"data: " + json.dumps(obj, separators=(",", ":")).encode() + b"\n\n"


def _timeout_s(request: Request, server_limit: int) -> float:
    """FR-17: a client may shorten the total time with x-lls-timeout-s, never lengthen it."""
    raw = request.headers.get("x-lls-timeout-s")
    if raw is None:
        return float(server_limit)
    try:
        v = float(raw)
    except ValueError:
        v = 0.0
    if not v > 0:
        raise ApiError("invalid_request", "x-lls-timeout-s must be a positive number", param="x-lls-timeout-s")
    return min(v, float(server_limit))


def _headers(ident: Any, lease: Any) -> dict[str, str]:
    return {"x-lls-tier": ident.tier, "x-lls-queue-wait-ms": str(lease.queue_wait_ms)}


class _ClientGone(Exception):
    pass


async def _wait_disconnect(request: Request) -> None:
    while (await request.receive())["type"] != "http.disconnect":
        pass


async def _unless_disconnected(request: Request, coro: Any) -> Any:
    """Run `coro` (queue wait + engine call); if the client hangs up first, cancel it (FR-16).

    Cancelling frees the queue entry or the running slot. Once an SSE response has started,
    Starlette's StreamingResponse does the same job for the stream itself.
    """
    work = asyncio.ensure_future(coro)
    watch = asyncio.ensure_future(_wait_disconnect(request))
    try:
        await asyncio.wait({work, watch}, return_when=asyncio.FIRST_COMPLETED)
        if work.done():
            return work.result()
        work.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await work
        raise _ClientGone
    finally:
        watch.cancel()
        if not work.done():
            work.cancel()


async def chat_completions(request: Request) -> JSONResponse | StreamingResponse:
    st = request.app.state
    settings, clock = st.settings, st.clock
    started = clock.now()

    ident = deps.identity(request)
    raw = await request.body()
    if len(raw) > settings.max_body_bytes:
        raise ApiError("request_too_large", "request body is too large")
    try:
        body = json.loads(raw)
    except ValueError:
        raise ApiError("invalid_request", "request body is not valid JSON") from None
    parsed = parse_chat_request(
        body,
        model_name=settings.model_name,
        tier=ident.tier,
        output_caps={"P0": settings.p0_max_output_tokens, "P1": settings.p1_max_output_tokens},
    )
    deadline = started + _timeout_s(request, settings.request_timeout_s)

    cid, created, model = "chatcmpl-" + secrets.token_hex(12), int(time.time()), parsed.request.model

    async def serve_json() -> JSONResponse:
        lease = await st.scheduler.submit(parsed, ident, parsed.session_id)
        async with lease:
            comp = await st.engine.chat(parsed.request, deadline)
        return JSONResponse(
            {
                "id": cid,
                "object": "chat.completion",
                "created": created,
                "model": model,
                "choices": [
                    {
                        "index": 0,
                        "message": {"role": "assistant", "content": comp.text},
                        "finish_reason": comp.finish_reason,
                    }
                ],
                "usage": _usage_dict(comp.usage),
            },
            headers=_headers(ident, lease),
        )

    async def open_stream() -> tuple[Any, Any, Any]:
        # Pull the first delta before answering so early failures are real HTTP errors.
        lease = await st.scheduler.submit(parsed, ident, parsed.session_id)
        agen = st.engine.chat_stream(parsed.request, deadline)
        try:
            return lease, agen, await agen.__anext__()
        except BaseException:
            lease.release()
            with contextlib.suppress(Exception):
                await agen.aclose()
            raise

    try:
        if not parsed.stream:
            return await _unless_disconnected(request, serve_json())
        lease, agen, first = await _unless_disconnected(request, open_stream())
    except _ClientGone:
        return Response(status_code=499)

    def chunk(delta: dict, finish: str | None = None) -> bytes:
        return _sse(
            {
                "id": cid,
                "object": "chat.completion.chunk",
                "created": created,
                "model": model,
                "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
            }
        )

    async def frames() -> AsyncIterator[bytes]:
        try:
            yield chunk({"role": "assistant", "content": ""})
            delta: Any = first
            while True:
                if delta.text:
                    yield chunk({"content": delta.text})
                if delta.finish_reason:
                    yield chunk({}, delta.finish_reason)
                    if parsed.include_usage and delta.usage:
                        yield _sse(
                            {
                                "id": cid,
                                "object": "chat.completion.chunk",
                                "created": created,
                                "model": model,
                                "choices": [],
                                "usage": _usage_dict(delta.usage),
                            }
                        )
                try:
                    delta = await agen.__anext__()
                except StopAsyncIteration:
                    break
            yield _DONE
        except ApiError as exc:  # failure after the first byte: report in-stream
            yield _sse(exc.body())
            yield _DONE
        finally:
            # Runs on normal end, error and client disconnect (task cancel): the slot is always freed.
            lease.release()
            with contextlib.suppress(Exception):
                await agen.aclose()

    return StreamingResponse(
        frames(),
        media_type="text/event-stream",
        headers={**_headers(ident, lease), "Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
