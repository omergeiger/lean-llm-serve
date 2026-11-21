"""Replay: a text-audit app (SM-2, FR-3, FR-6).

Use case: a batch job sends many documents one by one, each asking for a structured rewrite as JSON
(`json_schema`, not streamed). Checks the output parses and matches the schema, bad model output is an
explicit error (never a fake success), stream plus json_schema is refused, and quota stays exact.
"""

from __future__ import annotations

import json

from conftest import run
from lean_llm_serve.clock import FakeClock

from .common import RecEngine, assert_idle, build, chat, client_for

SCHEMA = {
    "type": "object",
    "properties": {"rewritten": {"type": "string"}, "issues": {"type": "array", "items": {"type": "string"}}},
    "required": ["rewritten", "issues"],
    "additionalProperties": False,
}
RF = {"type": "json_schema", "json_schema": {"name": "audit", "schema": SCHEMA, "strict": True}}


def setup(**env):
    clock, engine = FakeClock(), RecEngine()
    engine.auto = True
    app, s, ids = build(engine, clock, {"audit": ("P0", {}), "guest": ("P1", {})}, **env)
    return app, engine, s, ids


def test_batch_of_documents_returns_valid_structured_json_and_usage_adds_up():
    async def go():
        app, engine, s, ids = setup()
        total = 0
        async with client_for(app) as c:
            for i in range(6):
                engine.reply = json.dumps({"rewritten": f"clean text {i}", "issues": ["passive voice"] * (i % 3)})
                r = await chat(c, s["audit"], f"document {i} " + "word " * i, response_format=RF, max_tokens=200)
                assert r.status_code == 200 and r.headers["content-type"].startswith("application/json")
                body = r.json()
                out = json.loads(body["choices"][0]["message"]["content"])
                assert set(out) == {"rewritten", "issues"} and out["rewritten"] == f"clean text {i}"
                assert body["choices"][0]["finish_reason"] == "stop"
                total += body["usage"]["total_tokens"]
            assert total > 0
        assert_idle(app)

    run(go())


def test_bad_model_output_is_explicit_error_and_charged_without_leaks():
    async def go():
        app, engine, s, ids = setup()
        async with client_for(app) as c:
            engine.reply = '{"rewritten": 5}'  # wrong type, missing field
            bad = await chat(c, s["guest"], "doc 1", response_format=RF, max_tokens=200)
            assert bad.status_code == 502 and bad.json()["error"]["code"] == "structured_output_failed"
            used_after_bad = app.state.limits.tokens_used(ids["guest"])
            assert used_after_bad > 0  # generation happened, so it is charged
            engine.reply = '{"rewritten": "ok", "issues": []}'
            good = await chat(c, s["guest"], "doc 2", response_format=RF, max_tokens=200)
            assert good.status_code == 200
            assert app.state.limits.tokens_used(ids["guest"]) == used_after_bad + good.json()["usage"]["total_tokens"]
        assert_idle(app)

    run(go())


def test_stream_with_json_schema_is_refused_before_the_engine_runs():
    async def go():
        app, engine, s, ids = setup()
        async with client_for(app) as c:
            r = await chat(c, s["audit"], "doc", response_format=RF, stream=True)
        assert r.status_code == 400 and r.json()["error"]["code"] == "unsupported_feature"
        assert engine.started == [] and app.state.limits.tokens_used(ids["audit"]) == 0
        assert_idle(app)

    run(go())
