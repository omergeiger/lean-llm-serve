"""LlamaCppEngine against httpx.MockTransport: no server, no network, no model."""

import json

import httpx
import pytest

from conftest import run
from lean_llm_serve.clock import FakeClock
from lean_llm_serve.engine.base import ChatRequest
from lean_llm_serve.engine.llamacpp import MAX_LINE_BYTES, LlamaCppEngine, estimate_tokens
from lean_llm_serve.errors import ApiError

REQ = ChatRequest(model="m", messages=[{"role": "user", "content": "hi"}], max_tokens=16, temperature=0.2)


def sse(*frames: object, done: bool = True) -> bytes:
    out = b"".join(b"data: " + (f if isinstance(f, bytes) else json.dumps(f).encode()) + b"\n\n" for f in frames)
    return out + (b"data: [DONE]\n\n" if done else b"")


def chunk(text=None, finish=None, usage=None):
    obj = {"choices": [{"index": 0, "delta": {"content": text} if text is not None else {}, "finish_reason": finish}]}
    if usage:
        obj["usage"] = usage
    return obj


GOOD = sse(chunk("Hel"), chunk("lo"), chunk(None, "stop"), {"choices": [], "usage": {"prompt_tokens": 7, "completion_tokens": 2}})


def make(handler, **kw):
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    client = httpx.AsyncClient(transport=httpx.MockTransport(wrapped))
    return LlamaCppEngine(base_url="https://pod-8080.example.test", api_key="k-123", client=client, **kw), seen


def ok_stream(body=GOOD):
    return lambda r: httpx.Response(200, content=body, headers={"content-type": "text/event-stream"})


def code(coro) -> ApiError:
    with pytest.raises(ApiError) as e:
        run(coro)
    return e.value


def test_chat_streams_upstream_with_bearer_key_and_returns_usage():
    eng, seen = make(ok_stream())
    comp = run(eng.chat(REQ, None))
    assert (comp.text, comp.finish_reason) == ("Hello", "stop")
    assert (comp.usage.prompt_tokens, comp.usage.completion_tokens) == (7, 2)
    req = seen[0]
    assert req.url.path == "/v1/chat/completions" and req.headers["authorization"] == "Bearer k-123"
    body = json.loads(req.content)
    assert body["stream"] is True and body["stream_options"] == {"include_usage": True}
    assert body["max_tokens"] == 16 and body["temperature"] == 0.2 and "top_p" not in body


def test_chat_stream_yields_deltas_then_final_with_usage():
    async def go():
        eng, _ = make(ok_stream())
        return [d async for d in eng.chat_stream(REQ, None)]

    deltas = run(go())
    assert [d.text for d in deltas] == ["Hel", "lo", ""]
    assert deltas[-1].finish_reason == "stop" and deltas[-1].usage.total_tokens == 9


def test_json_schema_is_sent_as_response_format():
    eng, seen = make(ok_stream())
    schema = {"type": "object"}
    run(eng.chat(ChatRequest("m", REQ.messages, 8, json_schema=schema), None))
    assert json.loads(seen[0].content)["response_format"] == {"type": "json_schema", "json_schema": {"schema": schema}}


def test_missing_usage_is_counted_not_fatal():
    body = sse(chunk("a"), chunk("b"), chunk(None, "length"))

    def handler(r):
        if r.url.path == "/tokenize":
            return httpx.Response(200, json={"tokens": [1, 2, 3]})
        return httpx.Response(200, content=body)

    eng, _ = make(handler)
    comp = run(eng.chat(REQ, None))
    assert comp.finish_reason == "length" and comp.usage.completion_tokens == 2 and comp.usage.prompt_tokens == 3 + 4


def test_tokenize_posts_content_and_counts_tokens():
    eng, seen = make(lambda r: httpx.Response(200, json={"tokens": list(range(10))}))
    assert run(eng.tokenize(REQ.messages)) == 10 + 4
    assert seen[0].url.path == "/tokenize" and "content" in json.loads(seen[0].content)


@pytest.mark.parametrize("payload", [{"tokens": "x"}, {"nope": 1}, [1, 2]])
def test_tokenize_strict_parsing(payload):
    eng, _ = make(lambda r: httpx.Response(200, json=payload))
    assert code(eng.tokenize(REQ.messages)).code == "internal_error"


@pytest.mark.parametrize(
    "bad",
    [
        sse(b"not json"),
        sse([1, 2]),
        sse({"choices": "x"}),
        sse({"choices": [{"delta": {"content": 5}}]}),
        sse({"choices": [], "usage": {"prompt_tokens": "a", "completion_tokens": 1}}),
        sse({"error": {"message": "boom"}}),
    ],
)
def test_malformed_frames_are_rejected(bad):
    eng, _ = make(ok_stream(bad))
    assert code(eng.chat(REQ, None)).code == "internal_error"


def test_oversized_line_is_rejected():
    eng, _ = make(ok_stream(b"data: " + b"x" * (MAX_LINE_BYTES + 10)))
    assert code(eng.chat(REQ, None)).code == "internal_error"


def test_truncated_stream_means_host_lost_and_notifies():
    lost = []
    eng, _ = make(ok_stream(sse(chunk("a"), done=False)), on_lost=lambda: lost.append(1))
    err = code(eng.chat(REQ, None))
    assert err.code == "model_warming" and err.retry_after_s and lost == [1]


@pytest.mark.parametrize(
    "status,expected",
    [(503, "model_warming"), (429, "model_warming"), (400, "invalid_request"), (401, "internal_error"), (500, "internal_error")],
)
def test_upstream_status_mapping_never_echoes_body(status, expected):
    eng, _ = make(lambda r: httpx.Response(status, text="SECRET PROMPT TEXT"))
    err = code(eng.chat(REQ, None))
    assert err.code == expected and "SECRET" not in err.message


def test_connect_error_is_model_warming_and_notifies_host():
    def boom(request):
        raise httpx.ConnectError("down")

    lost = []
    eng, _ = make(boom, on_lost=lambda: lost.append(1))
    assert code(eng.chat(REQ, None)).code == "model_warming" and lost == [1]


def test_read_timeout_is_generation_timeout():
    def slow(request):
        raise httpx.ReadTimeout("slow")

    eng, _ = make(slow)
    assert code(eng.chat(REQ, None)).code == "generation_timeout"


def test_deadline_already_passed():
    clock = FakeClock()
    eng, seen = make(ok_stream(), clock=clock)
    assert code(eng.chat(REQ, clock.now() - 1)).code == "generation_timeout" and not seen


def test_redirects_are_not_followed():
    def handler(r):
        return httpx.Response(302, headers={"location": "https://evil.example/steal"})

    eng, seen = make(handler)
    assert code(eng.chat(REQ, None)).code == "internal_error" and len(seen) == 1


def test_unbound_engine_is_model_warming_and_makes_no_request():
    eng = LlamaCppEngine()
    assert code(eng.chat(REQ, None)).code == "model_warming"
    assert run(eng.health()) is False


def test_bind_validates_url_and_unbind_discards_key():
    eng = LlamaCppEngine()
    for bad in ("ftp://x", "https://user:pw@x", "nothost"):
        with pytest.raises(ValueError):
            eng.bind(bad, "k")
    eng.bind("https://x.example/", "k")
    assert eng.bound
    eng.unbind()
    assert not eng.bound and eng._key is None


def test_health_maps_status():
    eng, _ = make(lambda r: httpx.Response(503))
    assert run(eng.health()) is False
    eng, seen = make(lambda r: httpx.Response(200, json={"status": "ok"}))
    assert run(eng.health()) is True and seen[0].url.path == "/health"


def test_estimate_tokens_is_chars_over_three_rounded_up():
    assert estimate_tokens([{"role": "user", "content": "x" * 10}]) == 4


def test_health_never_reads_the_response_body():
    class Huge(httpx.AsyncByteStream):
        read = False

        async def __aiter__(self):
            Huge.read = True
            yield b"x" * (50 * 1024 * 1024)

    eng, _ = make(lambda r: httpx.Response(200, stream=Huge()))
    assert run(eng.health()) is True and Huge.read is False


def test_estimate_counts_utf8_bytes_so_cjk_is_not_undercounted():
    assert estimate_tokens([{"role": "user", "content": "你" * 30}]) == 30  # 90 bytes / 3; chars/3 gave 10
    assert estimate_tokens([{"role": "user", "content": "x" * 30}]) == 10


def test_clients_ignore_proxy_and_netrc_environment():
    assert LlamaCppEngine(base_url="https://pod-8080.example.test", api_key="k")._http().trust_env is False
