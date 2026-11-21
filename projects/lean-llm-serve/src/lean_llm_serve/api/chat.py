"""POST /v1/chat/completions, JSON and SSE, through the scheduler (FR-1, FR-5, FR-13..18)."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import secrets
import time
from collections.abc import AsyncIterator
from typing import Any

from starlette.requests import Request
from starlette.responses import JSONResponse, Response, StreamingResponse

from .. import deps, guard
from ..engine.base import Usage
from ..errors import ApiError
from ..structured import validate_output
from ..validate import parse_chat_request

log = logging.getLogger("lean_llm_serve")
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
    box: dict[str, Any] = {}
    try:
        return await _chat(request, box)
    except ApiError as exc:
        if "rec" in box:
            box["rec"]("error", error_code=exc.code)
        raise
    except Exception:
        if "rec" in box:
            box["rec"]("error", error_code="internal_error")
        raise


async def _chat(request: Request, box: dict[str, Any]) -> JSONResponse | StreamingResponse:
    st = request.app.state
    settings, clock = st.settings, st.clock
    started = clock.now()

    guard.check_content_length(request, settings.max_body_bytes)  # cheap, before any auth work
    ident = deps.identity(request)
    recorded = False

    def rec(
        status: str,
        *,
        error_code: str | None = None,
        stream: bool = False,
        prompt: int = 0,
        completion: int = 0,
        wait_ms: int = 0,
    ) -> int | None:
        """FR-23: one metadata row per authenticated request, once. A write failure never fails the request."""
        nonlocal recorded
        if recorded:
            return None
        recorded = True
        try:
            return st.ledger.record_request(
                ident.key_id,
                ident.tier,
                status,
                error_code=error_code,
                stream=stream,
                prompt_tokens=prompt,
                completion_tokens=completion,
                queue_wait_ms=wait_ms,
                duration_ms=int((clock.now() - started) * 1000),
            )
        except Exception:
            log.warning("request_record_failed")
            return None

    box["rec"] = rec
    raw = await guard.read_body(request, settings.max_body_bytes)
    try:
        body = json.loads(raw)
    except (ValueError, RecursionError):  # RecursionError: a deeply nested body inside the size cap
        raise ApiError("invalid_request", "request body is not valid JSON") from None
    parsed = parse_chat_request(
        body,
        model_name=settings.model_name,
        tier=ident.tier,
        output_caps=st.limits.max_output,
    )
    # Admission (design 3 steps 4-6): token limits, request rate, then the daily-token reservation.
    # Asleep: chars/3 estimate, settled from engine usage later. Counting never wakes the GPU.
    # The rate check goes first so a key over its limit never costs an engine /tokenize call.
    st.limits.check_rate(ident)
    prompt_tokens = await st.host.count_tokens(parsed.request.messages)
    st.limits.check_input(ident.tier, prompt_tokens)
    if (refused := st.budget.refusal(ident.tier)) is not None:  # design 3 step 5: stage before quota and wake limits
        raise refused
    res = st.limits.reserve(ident, prompt_tokens + parsed.request.max_tokens)
    deadline = started + _timeout_s(request, settings.request_timeout_s)

    cid, created, model = "chatcmpl-" + secrets.token_hex(12), int(time.time()), parsed.request.model

    def messages_json() -> str:
        return json.dumps(parsed.request.messages)

    admitted = False  # True once a slot was granted: from then on the engine may have spent GPU time

    async def get_slot() -> Any:
        """Queue for a slot, then re-check the budget (S17): a request admitted before the cap and queued across it
        gets budget_cap_reached, not a call into a draining or stopped host."""
        lease = await st.scheduler.submit(parsed, ident, parsed.session_id)
        if (refused := st.budget.refusal(ident.tier)) is not None:
            lease.release()
            raise refused
        return lease

    async def serve_json() -> JSONResponse:
        nonlocal admitted
        lease = await get_slot()
        admitted = True
        async with lease:
            comp = await st.engine.chat(parsed.request, deadline)
        res.settle(comp.usage.total_tokens)
        if parsed.request.json_schema is not None:
            validate_output(comp.text, parsed.request.json_schema)  # FR-3: never a success with invalid JSON
        rid = rec("ok", prompt=comp.usage.prompt_tokens, completion=comp.usage.completion_tokens, wait_ms=lease.queue_wait_ms)
        st.ledger.record_content(rid, ident.key_id, ident.tier, cid, messages_json(), comp.text)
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
        nonlocal admitted
        lease = await get_slot()
        admitted = True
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
        # FR-16: the caller hung up. Before a slot was granted charge only the input. After, the engine may
        # have generated up to the reservation and a non-streaming caller cannot be metered, so keep it all
        # (otherwise hanging up just before the end would make unlimited generation free of quota).
        res.settle(res.reserved if admitted else prompt_tokens)
        rec("client_gone", prompt=prompt_tokens)
        return Response(status_code=499)
    except BaseException:
        res.settle(0)  # rejected or failed before any output reached the caller
        raise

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

    class _StreamState:
        streamed = 0  # text deltas sent (about one token each); used if the stream ends without usage
        final: Usage | None = None
        done = False
        text: list[str] = []  # P0 only: P1 text is never buffered (SM-7)

    state = _StreamState()
    keep_text = ident.tier == "P0"

    async def finish() -> None:
        """Free the slot and settle the quota reservation to what was produced. Idempotent.

        Runs from frames() on normal end, error and disconnect, and from _Stream below for the case
        where the response is dropped before frames() ever started (a generator that never ran does
        not run its finally block), which would otherwise leak the slot and the reservation.
        """
        if state.done:
            return
        state.done = True
        res.settle(state.final.total_tokens if state.final else prompt_tokens + state.streamed)
        u = state.final
        rid = rec(
            "ok" if u else "client_gone",
            stream=True,
            prompt=u.prompt_tokens if u else prompt_tokens,
            completion=u.completion_tokens if u else state.streamed,
            wait_ms=lease.queue_wait_ms,
        )
        if u and keep_text:
            st.ledger.record_content(rid, ident.key_id, ident.tier, cid, messages_json(), "".join(state.text))
        lease.release()
        with contextlib.suppress(Exception):
            await agen.aclose()

    class _Stream(StreamingResponse):
        async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
            try:
                await super().__call__(scope, receive, send)
            finally:
                await finish()

    async def frames() -> AsyncIterator[bytes]:
        try:
            yield chunk({"role": "assistant", "content": ""})
            delta: Any = first
            while True:
                if delta.text:
                    state.streamed += 1
                    if keep_text:
                        state.text.append(delta.text)
                    yield chunk({"content": delta.text})
                if delta.finish_reason:
                    state.final = delta.usage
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
            await finish()

    return _Stream(
        frames(),
        media_type="text/event-stream",
        headers={**_headers(ident, lease), "Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
