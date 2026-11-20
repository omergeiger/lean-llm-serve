import pytest

from conftest import run
from lean_llm_serve.clock import FakeClock
from lean_llm_serve.engine.base import ChatRequest
from lean_llm_serve.engine.mock import MockEngine
from lean_llm_serve.errors import ApiError


def req(text="hello world", max_tokens=100):
    return ChatRequest(model="m", messages=[{"role": "user", "content": text}], max_tokens=max_tokens)


async def collect(engine, r, deadline=None):
    return [d async for d in engine.chat_stream(r, deadline)]


def test_deterministic_and_usage_matches_whitespace_tokens():
    e = MockEngine()
    a, b = run(e.chat(req("abc"), None)), run(e.chat(req("abc"), None))
    assert a == b
    assert a.usage.completion_tokens == len(a.text.split())
    assert a.usage.prompt_tokens == 1 and a.finish_reason == "stop"


def test_length_depends_on_input_length_not_content():
    e = MockEngine()
    assert run(e.chat(req("aaaa"), None)).text == run(e.chat(req("bbbb"), None)).text


def test_max_tokens_truncates_with_finish_length():
    c = run(MockEngine().chat(req(max_tokens=2), None))
    assert c.finish_reason == "length" and c.usage.completion_tokens == 2


def test_stream_ends_with_usage_delta():
    deltas = run(collect(MockEngine(), req()))
    assert deltas[-1].usage is not None and deltas[-1].finish_reason == "stop"
    assert "".join(d.text for d in deltas) == run(MockEngine().chat(req(), None)).text


@pytest.mark.parametrize("kind,code", [("timeout", "generation_timeout"), ("error", "internal_error"),
                                       ("disconnect", "model_warming")])
def test_failure_injection(kind, code):
    e = MockEngine(fail=kind, fail_after_tokens=2)
    with pytest.raises(ApiError) as ei:
        run(collect(e, req()))
    assert ei.value.code == code


def test_deadline_enforced_with_fake_clock():
    async def go():
        clock = FakeClock()
        e = MockEngine(clock=clock, tokens_per_s=1.0)  # 1 s per token
        task = __import__("asyncio").ensure_future(e.chat(req(), clock.now() + 2.5))
        await clock.advance(10)
        return await task

    with pytest.raises(ApiError) as ei:
        run(go())
    assert ei.value.code == "generation_timeout"
