"""Replay: a language-tutor app (SM-3, FR-4, FR-6).

Use case: a learner session is several calls in a row (explain, quiz, check the answer, give feedback),
each call re-sending the growing conversation with the same `session_id`; some replies stream. Checks every
call is accepted, history growth shows in prompt tokens, sessions of two learners stay separate, and the
per-minute limit and the daily token quota hold exactly (fake clock for the minute and the day).
"""

from __future__ import annotations

from conftest import run
from lean_llm_serve.clock import FakeClock

from .common import URL, RecEngine, assert_idle, build, client_for

KEYS = {
    "owner": ("P0", {}),
    "learner1": ("P1", {}),
    "learner2": ("P1", {"req_per_min": 4}),
    "learner3": ("P1", {"tokens_per_day": 60}),
}


def setup(**env):
    clock, engine = FakeClock(), RecEngine()
    engine.auto = True
    app, s, ids = build(engine, clock, KEYS, **env)
    return app, clock, engine, s, ids


class Session:
    """Client side of one tutor session: history grows by the reply and a new user turn each call."""

    def __init__(self, c, secret, sid):
        self.c, self.h, self.sid, self.prompt_tokens, self.calls = c, {"Authorization": f"Bearer {secret}"}, sid, [], 0
        self.messages = [{"role": "system", "content": "You are a patient English tutor."}]

    async def say(self, text, **extra):
        self.messages.append({"role": "user", "content": text})
        r = await self.c.post(URL, json={"messages": self.messages, "session_id": self.sid, **extra}, headers=self.h)
        self.calls += 1
        if r.status_code == 200 and not extra.get("stream"):
            body = r.json()
            self.prompt_tokens.append(body["usage"]["prompt_tokens"])
            self.messages.append({"role": "assistant", "content": body["choices"][0]["message"]["content"]})
        return r


def test_session_of_several_calls_with_growing_history_and_streamed_reply():
    async def go():
        app, clock, engine, s, ids = setup()
        async with client_for(app) as c:
            sess = Session(c, s["learner1"], "lesson_1")
            for turn in ("teach me the past perfect", "give me a quiz", "I had went home", "explain my mistake"):
                assert (await sess.say(turn, max_tokens=64)).status_code == 200
            streamed = await sess.say(
                "one more example, please", stream=True, stream_options={"include_usage": True}, max_tokens=64
            )
            assert streamed.status_code == 200 and streamed.text.rstrip().endswith("data: [DONE]")
            assert '"usage"' in streamed.text  # final usage chunk
        assert sess.calls == 5
        assert sess.prompt_tokens == sorted(sess.prompt_tokens) and sess.prompt_tokens[0] < sess.prompt_tokens[-1]
        assert_idle(app)

    run(go())


def test_two_learners_sessions_are_separate_and_per_minute_limit_resets():
    async def go():
        app, clock, engine, s, ids = setup()
        async with client_for(app) as c:
            a, b = Session(c, s["learner2"], "lesson_a"), Session(c, s["learner1"], "lesson_a")  # same session id, other key
            codes = [(await a.say(f"q{i}", max_tokens=8)).status_code for i in range(5)]
            assert codes == [200, 200, 200, 200, 429]  # req_per_min=4 on learner2 only
            limited = await a.say("q5", max_tokens=8)
            assert limited.status_code == 429 and int(limited.headers["retry-after"]) >= 1
            assert (await b.say("hello", max_tokens=8)).status_code == 200  # the other learner is unaffected
            await clock.advance(61)
            assert (await a.say("q6", max_tokens=8)).status_code == 200
        assert_idle(app)

    run(go())


def test_daily_token_quota_is_exact_and_resets_at_the_utc_day():
    async def go():
        app, clock, engine, s, ids = setup()
        used, codes = 0, []
        async with client_for(app) as c:
            sess = Session(c, s["learner3"], "lesson_q")
            for i in range(6):
                r = await sess.say(f"practice sentence number {i}", max_tokens=30)
                codes.append(r.status_code)
                if r.status_code == 200:
                    used += r.json()["usage"]["total_tokens"]
            assert app.state.limits.tokens_used(ids["learner3"]) == used  # settled to actual, no reservation left over
            assert codes[0] == 200 and codes[-1] == 429 and r.json()["error"]["code"] == "quota_exceeded"
            assert used <= 60  # never serves past the daily cap
            await clock.advance(86400)  # next UTC day
            r = await sess.say("a fresh start", max_tokens=8)
            assert r.status_code == 200
        assert_idle(app)

    run(go())
