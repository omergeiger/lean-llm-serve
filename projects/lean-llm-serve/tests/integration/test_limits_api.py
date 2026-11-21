import json

import httpx
import pytest

from conftest import P0, SyncClient, bearer, keys_app, make_settings
from lean_llm_serve.app import create_app
from lean_llm_serve.clock import FakeClock
from lean_llm_serve.engine.mock import MockEngine

URL = "/v1/chat/completions"
MODEL = "qwen3-30b-a3b-instruct-2507"
BODY = {"model": MODEL, "messages": [{"role": "user", "content": "hello there"}]}  # 2 prompt tokens
SCHEMA = {"type": "object", "properties": {"verdict": {"type": "string"}}, "required": ["verdict"]}
RF = {"type": "json_schema", "json_schema": {"name": "v", "schema": SCHEMA, "strict": True}}


def err(r):
    return r.json()["error"]


def app_with(engine=None, **env):
    app, ks, clock = keys_app(engine=engine, **env)
    _, secret = ks.create("guest", "P1")
    _, admin = ks.create("admin", "P0")
    return SyncClient(app), app, bearer(secret), bearer(admin)


# ---- FR-7 input and output limits ---------------------------------------------------------


def test_input_over_the_tier_limit_is_rejected_before_queueing_naming_the_limit():
    c, app, g, a = app_with(P1_MAX_INPUT_TOKENS="3", P0_MAX_INPUT_TOKENS="100")
    long = {**BODY, "messages": [{"role": "user", "content": "one two three four"}]}
    r = c.post(URL, json=long, headers=g)
    assert r.status_code == 413 and err(r)["code"] == "request_too_large" and "P1 input limit is 3" in err(r)["message"]
    assert c.post(URL, json=long, headers=a).status_code == 200  # P0 limit is higher


def test_rejected_request_leaves_no_quota_reserved():
    c, app, g, _ = app_with(P1_MAX_INPUT_TOKENS="3")
    c.post(URL, json={**BODY, "messages": [{"role": "user", "content": "a b c d e"}]}, headers=g)
    assert app.state.limits.tokens_used(app.state.keys.resolve(g["Authorization"]).key_id) == 0


def test_max_tokens_over_the_tier_limit_is_rejected_naming_the_limit():
    c, _, g, a = app_with(P1_MAX_OUTPUT_TOKENS="10", P0_MAX_OUTPUT_TOKENS="50")
    r = c.post(URL, json={**BODY, "max_tokens": 11}, headers=g)
    assert r.status_code == 400 and "P1 output limit of 10" in err(r)["message"] and err(r)["param"] == "max_tokens"
    assert c.post(URL, json={**BODY, "max_tokens": 11}, headers=a).status_code == 200


# ---- FR-21 quotas -------------------------------------------------------------------------


def test_requests_per_minute_429_with_retry_after_and_p0_exempt():
    c, _, g, a = app_with(P1_REQUESTS_PER_MIN="2")
    assert [c.post(URL, json=BODY, headers=g).status_code for _ in range(2)] == [200, 200]
    r = c.post(URL, json=BODY, headers=g)
    assert r.status_code == 429 and err(r)["code"] == "rate_limit_exceeded" and int(r.headers["retry-after"]) >= 1
    assert all(c.post(URL, json=BODY, headers=a).status_code == 200 for _ in range(5))


def test_rate_window_slides_with_the_clock():
    c, app, g, _ = app_with(P1_REQUESTS_PER_MIN="1")
    clock = app.state.clock
    assert c.post(URL, json=BODY, headers=g).status_code == 200
    assert c.post(URL, json=BODY, headers=g).status_code == 429
    clock._now += 61
    assert c.post(URL, json=BODY, headers=g).status_code == 200


def test_daily_token_quota_reserves_up_front_and_names_the_reset():
    c, _, g, _ = app_with(P1_TOKENS_PER_DAY="100", P1_REQUESTS_PER_MIN="100")
    r = c.post(URL, json={**BODY, "max_tokens": 98}, headers=g)  # reserves 2 + 98 = 100, uses ~10
    assert r.status_code == 200
    r = c.post(URL, json={**BODY, "max_tokens": 95}, headers=g)  # 10 used + 97 > 100
    assert r.status_code == 429 and err(r)["code"] == "quota_exceeded" and int(r.headers["retry-after"]) >= 1
    assert c.post(URL, json={**BODY, "max_tokens": 50}, headers=g).status_code == 200  # fits after settling


def test_settle_charges_actual_tokens_json_and_stream():
    c, app, g, _ = app_with()
    kid = app.state.keys.resolve(g["Authorization"]).key_id
    r = c.post(URL, json=BODY, headers=g)
    used = r.json()["usage"]["total_tokens"]
    assert app.state.limits.tokens_used(kid) == used
    r = c.post(URL, json={**BODY, "stream": True, "stream_options": {"include_usage": True}}, headers=g)
    final = [json.loads(b[6:]) for b in r.text.split("\n\n") if b.startswith("data: {")][-1]
    assert app.state.limits.tokens_used(kid) == used + final["usage"]["total_tokens"]


def test_engine_failure_refunds_the_reservation():
    c, app, g, _ = app_with(engine=MockEngine(fail="error"))
    kid = app.state.keys.resolve(g["Authorization"]).key_id
    assert c.post(URL, json=BODY, headers=g).status_code == 500
    assert app.state.limits.tokens_used(kid) == 0


def test_quota_resets_on_the_next_utc_day():
    c, app, g, _ = app_with(P1_TOKENS_PER_DAY="100", P1_REQUESTS_PER_MIN="100")
    big = {**BODY, "max_tokens": 90}  # reserves 92; the mock then uses about 10
    assert c.post(URL, json=big, headers=g).status_code == 200
    r = c.post(URL, json=big, headers=g)
    assert r.status_code == 429 and err(r)["code"] == "quota_exceeded"
    app.state.clock._now += 86400
    assert c.post(URL, json=big, headers=g).status_code == 200


def test_per_key_override_beats_the_tier_default():
    app, ks, _ = keys_app(P1_REQUESTS_PER_MIN="1")
    _, secret = ks.create("vip", "P1", req_per_min=3)
    c = SyncClient(app)
    assert [c.post(URL, json=BODY, headers=bearer(secret)).status_code for _ in range(4)] == [200, 200, 200, 429]


# ---- FR-3 structured output ---------------------------------------------------------------


def test_json_schema_success_returns_valid_json():
    c, _, g, _ = app_with(engine=MockEngine(reply='{"verdict": "ok"}'))
    r = c.post(URL, json={**BODY, "response_format": RF}, headers=g)
    assert r.status_code == 200 and json.loads(r.json()["choices"][0]["message"]["content"]) == {"verdict": "ok"}


@pytest.mark.parametrize("reply", ['{"verdict": 3}', "not json at all", '{"other": 1}', ""])
def test_invalid_output_is_an_explicit_error_never_a_success(reply):
    c, app, g, _ = app_with(engine=MockEngine(reply=reply))
    r = c.post(URL, json={**BODY, "response_format": RF}, headers=g)
    assert r.status_code == 502 and err(r)["code"] == "structured_output_failed"
    assert "verdict" not in err(r)["message"] and "not json" not in r.text  # no output echoed
    kid = app.state.keys.resolve(g["Authorization"]).key_id
    assert app.state.limits.tokens_used(kid) > 0  # generation happened, so it is charged


def test_stream_with_json_schema_is_rejected():
    c, _, g, _ = app_with(engine=MockEngine(reply="{}"))
    r = c.post(URL, json={**BODY, "response_format": RF, "stream": True}, headers=g)
    assert r.status_code == 400 and err(r)["code"] == "unsupported_feature" and err(r)["param"] == "stream"


def test_invalid_schema_and_unsupported_formats_are_rejected():
    c, _, g, _ = app_with()
    bad = {"type": "json_schema", "json_schema": {"name": "x", "schema": {"type": "nonsense"}}}
    assert err(c.post(URL, json={**BODY, "response_format": bad}, headers=g))["code"] == "invalid_request"
    missing = {"type": "json_schema", "json_schema": {"name": "x"}}
    assert err(c.post(URL, json={**BODY, "response_format": missing}, headers=g))["code"] == "invalid_request"
    r = c.post(URL, json={**BODY, "response_format": {"type": "json_object"}}, headers=g)
    assert err(r)["code"] == "unsupported_feature"
    assert c.post(URL, json={**BODY, "response_format": {"type": "text"}}, headers=g).status_code == 200


def test_remote_ref_in_schema_cannot_trigger_a_fetch():
    schema = {"$ref": "https://example.invalid/schema.json"}
    c, _, g, _ = app_with(engine=MockEngine(reply="{}"))
    rf = {"type": "json_schema", "json_schema": {"name": "x", "schema": schema}}
    r = c.post(URL, json={**BODY, "response_format": rf}, headers=g)
    assert r.status_code == 502 and err(r)["code"] == "structured_output_failed"


# ---- FR-33 / S8 / S9 validation -----------------------------------------------------------


def test_m2_fields_session_id_charset_and_n():
    c, _, g, _ = app_with()
    assert err(c.post(URL, json={**BODY, "tools": [{"type": "function"}]}, headers=g))["code"] == "unsupported_feature"
    assert err(c.post(URL, json={**BODY, "n": 2}, headers=g))["code"] == "invalid_request"
    assert err(c.post(URL, json={**BODY, "session_id": "bad id!"}, headers=g))["param"] == "session_id"
    assert err(c.post(URL, json={**BODY, "user": "x" * 65}, headers=g))["code"] == "invalid_request"
    assert c.post(URL, json={**BODY, "session_id": "sess_1-A", "user": "u1"}, headers=g).status_code == 200


def test_validation_errors_do_not_echo_the_input():
    c, _, g, _ = app_with()
    secret_text = "TOP-SECRET-PROMPT"
    r = c.post(URL, json={"messages": [{"role": secret_text, "content": secret_text}]}, headers=g)
    assert r.status_code == 400 and secret_text not in r.text


# ---- FR-6 models --------------------------------------------------------------------------


def test_models_reports_the_context_length():
    c, _, g, _ = app_with(MODEL_CONTEXT_TOKENS="8192")
    d = c.get("/v1/models", headers=g).json()["data"]
    assert len(d) == 1 and d[0]["id"] == MODEL and d[0]["context_length"] == 8192


# ---- FR-4: raw httpx shaped like the OpenAI SDK (no SDK dependency) -----------------------

SDK_HEADERS = {
    "Accept": "application/json",
    "Content-Type": "application/json",
    "User-Agent": "OpenAI/Python 1.99.0",
    "X-Stainless-Lang": "python",
    "X-Stainless-Package-Version": "1.99.0",
    "X-Stainless-Async": "false",
    "OpenAI-Organization": "org-ignored",
}


def test_sdk_shaped_json_request_and_response_parse():
    c, _, g, _ = app_with()
    body = {
        "model": MODEL,
        "messages": [{"role": "system", "content": "be brief"}, {"role": "user", "content": "hi"}],
        "temperature": 0.2,
        "top_p": 1,
        "max_completion_tokens": 64,
        "n": 1,
        "stream": False,
        "user": "app-1",
        "presence_penalty": 0,
        "frequency_penalty": 0,
        "logit_bias": None,
    }
    r = c.post(URL, json=body, headers={**SDK_HEADERS, **g})
    d = r.json()
    assert r.status_code == 200 and d["object"] == "chat.completion" and d["model"] == MODEL
    assert d["choices"][0]["message"]["role"] == "assistant" and d["choices"][0]["finish_reason"] in ("stop", "length")
    assert set(d["usage"]) == {"prompt_tokens", "completion_tokens", "total_tokens"}


def test_sdk_shaped_stream_parses_like_the_sdk_does():
    c, _, g, _ = app_with()
    r = c.post(URL, json={**BODY, "stream": True, "stream_options": {"include_usage": True}}, headers={**SDK_HEADERS, **g})
    assert r.headers["content-type"].startswith("text/event-stream")
    frames = [b[6:] for b in r.text.split("\n\n") if b.startswith("data: ")]
    assert frames[-1] == "[DONE]"
    chunks = [json.loads(f) for f in frames[:-1]]
    assert all(ch["object"] == "chat.completion.chunk" for ch in chunks)
    assert chunks[0]["choices"][0]["delta"]["role"] == "assistant"
    assert chunks[-1]["choices"] == [] and chunks[-1]["usage"]["total_tokens"] > 0
    assert "".join(ch["choices"][0]["delta"].get("content", "") for ch in chunks if ch["choices"])


def test_base_url_with_v1_prefix_works_with_a_real_httpx_client():
    app, ks, _ = keys_app()
    _, secret = ks.create("admin", "P0")

    async def go():
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test/v1", headers=bearer(secret)) as c:
            return (await c.get("/models")).status_code, (await c.post("/chat/completions", json=BODY)).status_code

    import asyncio

    assert asyncio.run(go()) == (200, 200)


# ---- FR-17: the client may shorten the total time, never lengthen it ----------------------


def test_client_timeout_longer_than_the_server_limit_is_clamped_to_it():
    import asyncio

    async def go():
        clock = FakeClock()
        engine = MockEngine(clock=clock, tokens_per_s=1.0, reply=" ".join(["w"] * 30))  # 30 fake seconds
        app = create_app(make_settings(REQUEST_TIMEOUT_S="5"), engine=engine, clock=clock)
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as c:
            task = asyncio.create_task(c.post(URL, json=BODY, headers={**P0, "x-lls-timeout-s": "99999"}))
            await asyncio.sleep(0.05)
            await clock.advance(6)  # past the server's 5 s, far inside the client's 99999 s
            r = await task
            return r.status_code, r.json()["error"]["code"]

    assert asyncio.run(go()) == (504, "generation_timeout")


def test_deeply_nested_json_is_a_400_not_a_500():
    c, _, h, _ = app_with()
    r = c.post(URL, headers={**h, "content-type": "application/json"}, content=b"[" * 200_000)
    assert r.status_code == 400 and err(r)["code"] == "invalid_request"
