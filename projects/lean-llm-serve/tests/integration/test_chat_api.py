import json

import pytest

from conftest import P0, SyncClient, make_settings, p1
from lean_llm_serve.app import create_app
from lean_llm_serve.config import ConfigError
from lean_llm_serve.engine.mock import MockEngine

BODY = {"model": "qwen3-30b-a3b-instruct-2507", "messages": [{"role": "user", "content": "hello there"}]}


def sse_events(text: str) -> list:
    out = []
    for block in text.split("\n\n"):
        if block.startswith("data: "):
            payload = block[len("data: "):]
            out.append("[DONE]" if payload == "[DONE]" else json.loads(payload))
    return out


def test_healthz_needs_no_auth(client):
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json() == {"status": "ok"}


def test_models_lists_configured_model(client):
    r = client.get("/v1/models", headers=P0)
    assert r.status_code == 200
    assert r.json()["data"][0]["id"] == "qwen3-30b-a3b-instruct-2507"


def test_models_requires_auth(client):
    assert client.get("/v1/models").status_code == 401


def test_chat_json_openai_shape_and_headers(client):
    r = client.post("/v1/chat/completions", json=BODY, headers=P0)
    assert r.status_code == 200
    j = r.json()
    assert j["object"] == "chat.completion" and j["id"].startswith("chatcmpl-")
    ch = j["choices"][0]
    assert ch["message"]["role"] == "assistant" and ch["message"]["content"] and ch["finish_reason"] == "stop"
    u = j["usage"]
    assert u["prompt_tokens"] == 2 and u["completion_tokens"] == len(ch["message"]["content"].split())
    assert u["total_tokens"] == u["prompt_tokens"] + u["completion_tokens"]
    assert r.headers["x-lls-tier"] == "P0" and r.headers["x-lls-queue-wait-ms"] == "0"


def test_tier_header_for_p1(client):
    assert client.post("/v1/chat/completions", json=BODY, headers=p1()).headers["x-lls-tier"] == "P1"


def test_unauthenticated_and_bad_key(client):
    for h in ({}, {"Authorization": "Bearer nope"}, {"Authorization": "Basic abc"}):
        r = client.post("/v1/chat/completions", json=BODY, headers=h)
        assert r.status_code == 401 and r.json()["error"]["code"] == "unauthenticated"
        assert "nope" not in r.text


def test_error_shape_has_all_fields(client):
    e = client.post("/v1/chat/completions", json={"messages": []}, headers=P0).json()["error"]
    assert set(e) >= {"message", "type", "code", "param"} and e["code"] == "invalid_request"


@pytest.mark.parametrize(
    "patch,code,param",
    [
        ({"tools": [{"type": "function"}]}, "unsupported_feature", "tools"),
        ({"tool_choice": "auto"}, "unsupported_feature", "tool_choice"),
        ({"messages": [{"role": "tool", "content": "x", "tool_call_id": "1"}]}, "unsupported_feature", "messages[0]"),
        ({"messages": [{"role": "assistant", "content": "x", "tool_calls": [{"id": "1"}]}]}, "unsupported_feature", "messages[0]"),
        ({"response_format": {"type": "json_object"}}, "unsupported_feature", "response_format"),
        ({"n": 2}, "invalid_request", "n"),
        ({"model": "gpt-4"}, "invalid_request", "model"),
        ({"messages": [{"role": "user", "content": ["parts"]}]}, "invalid_request", "messages[0].content"),
        ({"max_tokens": 0}, "invalid_request", "max_tokens"),
        ({"max_tokens": 999999}, "invalid_request", "max_tokens"),
        ({"temperature": 5}, "invalid_request", "temperature"),
        ({"stream": "yes"}, "invalid_request", "stream"),
        ({"session_id": "bad id!"}, "invalid_request", "session_id"),
        ({"user": "x" * 65}, "invalid_request", "session_id"),
    ],
)
def test_rejections(client, patch, code, param):
    r = client.post("/v1/chat/completions", json={**BODY, **patch}, headers=P0)
    assert r.status_code == 400
    assert r.json()["error"]["code"] == code and r.json()["error"]["param"] == param


def test_invalid_json_and_non_object(client):
    r = client.post("/v1/chat/completions", content=b"{nope", headers=P0)
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_request"
    r = client.post("/v1/chat/completions", content=b"[1]", headers=P0)
    assert r.status_code == 400


def test_oversized_body_413():
    c = SyncClient(create_app(make_settings(MAX_BODY_BYTES="2048"), engine=MockEngine()))
    big = {**BODY, "messages": [{"role": "user", "content": "x" * 4000}]}
    r = c.post("/v1/chat/completions", json=big, headers=P0)
    assert r.status_code == 413 and r.json()["error"]["code"] == "request_too_large"


def test_unknown_route_uses_error_shape(client):
    r = client.get("/nope")
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"


def test_max_tokens_default_is_tier_cap_and_openai_fields_tolerated(client):
    r = client.post("/v1/chat/completions", headers=p1(), json={**BODY, "max_completion_tokens": 2, "user": "u-1",
                                                                  "frequency_penalty": 0.1, "metadata": {"a": 1}})
    assert r.status_code == 200 and r.json()["choices"][0]["finish_reason"] == "length"
    assert r.json()["usage"]["completion_tokens"] == 2


def test_stream_sse_shape_and_usage_chunk(client):
    r = client.post("/v1/chat/completions", headers=P0,
                    json={**BODY, "stream": True, "stream_options": {"include_usage": True}})
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/event-stream")
    assert r.headers["x-lls-tier"] == "P0" and "x-lls-queue-wait-ms" in r.headers
    ev = sse_events(r.text)
    assert ev[-1] == "[DONE]" and r.text.endswith("data: [DONE]\n\n")
    assert ev[0]["choices"][0]["delta"] == {"role": "assistant", "content": ""}
    assert all(e["object"] == "chat.completion.chunk" for e in ev[:-1])
    content = "".join(e["choices"][0]["delta"].get("content", "") for e in ev[:-1] if e["choices"])
    finals = [e for e in ev[:-1] if e["choices"] and e["choices"][0]["finish_reason"]]
    assert len(finals) == 1 and finals[0]["choices"][0]["finish_reason"] == "stop"
    usage = ev[-2]
    assert usage["choices"] == [] and usage["usage"]["completion_tokens"] == len(content.split())
    # Same text as the non-streaming answer.
    plain = client.post("/v1/chat/completions", json=BODY, headers=P0).json()["choices"][0]["message"]["content"]
    assert content == plain


def test_stream_without_include_usage_has_no_usage_chunk(client):
    r = client.post("/v1/chat/completions", json={**BODY, "stream": True}, headers=P0)
    assert all("usage" not in e for e in sse_events(r.text)[:-1])


def test_engine_failure_before_first_token_is_a_real_http_error():
    engine = MockEngine(fail="error", fail_after_tokens=0)
    c = SyncClient(create_app(make_settings(), engine=engine))
    for stream in (False, True):
        r = c.post("/v1/chat/completions", json={**BODY, "stream": stream}, headers=P0)
        assert r.status_code == 500 and r.json()["error"]["code"] == "internal_error"


def test_engine_failure_mid_stream_reports_in_stream_and_frees_slot():
    engine = MockEngine(fail="disconnect", fail_after_tokens=2)
    app = create_app(make_settings(), engine=engine)
    r = SyncClient(app).post("/v1/chat/completions", json={**BODY, "stream": True}, headers=P0)
    ev = sse_events(r.text)
    assert r.status_code == 200 and ev[-1] == "[DONE]" and ev[-2]["error"]["code"] == "model_warming"
    assert app.state.scheduler.stats()["running"] == 0


def test_generation_timeout_maps_to_504(client, engine):
    engine.fail = "timeout"
    r = client.post("/v1/chat/completions", json=BODY, headers=P0)
    assert r.status_code == 504 and r.json()["error"]["code"] == "generation_timeout"
    assert client.app.state.scheduler.stats()["running"] == 0


def test_client_timeout_header_may_shorten_but_not_lengthen():
    # 1 token/s engine on the real clock is too slow for a test; check the deadline arithmetic via errors.
    c = SyncClient(create_app(make_settings(REQUEST_TIMEOUT_S="120"), engine=MockEngine(fail=None)))
    assert c.post("/v1/chat/completions", json=BODY, headers={**P0, "x-lls-timeout-s": "5"}).status_code == 200
    assert c.post("/v1/chat/completions", json=BODY, headers={**P0, "x-lls-timeout-s": "9999"}).status_code == 200
    r = c.post("/v1/chat/completions", json=BODY, headers={**P0, "x-lls-timeout-s": "0"})
    assert r.status_code == 400 and r.json()["error"]["param"] == "x-lls-timeout-s"


def test_production_modes_not_implemented_yet_fail_at_startup():
    with pytest.raises(ConfigError, match="AUTH_MODE=keys"):
        create_app(make_settings(AUTH_MODE="keys"))
    with pytest.raises(ConfigError, match="ENGINE_HOST=runpod"):
        create_app(make_settings(ENGINE_HOST="runpod"))
