import pytest

from conftest import make_settings
from lean_llm_serve.auth import Identity
from lean_llm_serve.clock import FakeClock
from lean_llm_serve.errors import ApiError
from lean_llm_serve.limits import Limits, seconds_to_utc_midnight, utc_day
from lean_llm_serve.store import Store

P1 = Identity("k1", "P1", "guest")
P0 = Identity("k0", "P0", "admin")


def make(**env):
    clock = FakeClock()
    return Limits(make_settings(**env), Store.open(":memory:"), clock), clock


def test_input_limit_is_per_tier_and_names_the_limit():
    lim, _ = make(P1_MAX_INPUT_TOKENS="100", P0_MAX_INPUT_TOKENS="200")
    lim.check_input("P1", 100)
    with pytest.raises(ApiError) as e:
        lim.check_input("P1", 101)
    assert e.value.code == "request_too_large" and "100" in e.value.message and "P1" in e.value.message
    lim.check_input("P0", 200)


def test_rate_limit_sliding_window_and_retry_after():
    lim, clock = make(P1_REQUESTS_PER_MIN="3")
    for _ in range(3):
        lim.check_rate(P1)
        clock._now += 10
    with pytest.raises(ApiError) as e:
        lim.check_rate(P1)  # oldest request was 30 s ago
    assert e.value.code == "rate_limit_exceeded" and e.value.retry_after_s == 30
    clock._now += 30
    lim.check_rate(P1)


def test_p0_has_no_default_rate_limit_but_a_key_override_applies():
    lim, _ = make(P1_REQUESTS_PER_MIN="1")
    for _ in range(50):
        lim.check_rate(P0)
    lim.check_rate(Identity("k2", "P1", "vip", req_per_min=5))
    for _ in range(4):
        lim.check_rate(Identity("k2", "P1", "vip", req_per_min=5))
    with pytest.raises(ApiError):
        lim.check_rate(Identity("k2", "P1", "vip", req_per_min=5))


def test_rate_limit_is_per_key():
    lim, _ = make(P1_REQUESTS_PER_MIN="1")
    lim.check_rate(P1)
    lim.check_rate(Identity("k9", "P1", "other"))
    with pytest.raises(ApiError):
        lim.check_rate(P1)


def test_reserve_then_settle_to_actual_usage():
    lim, _ = make(P1_TOKENS_PER_DAY="1000")
    r = lim.reserve(P1, 600)
    assert lim.tokens_used("k1") == 600
    r.settle(150)
    assert lim.tokens_used("k1") == 150
    r.settle(0)  # settling is one-shot
    assert lim.tokens_used("k1") == 150


def test_quota_exceeded_carries_time_to_utc_midnight():
    lim, clock = make(P1_TOKENS_PER_DAY="1000")
    lim.reserve(P1, 700)
    with pytest.raises(ApiError) as e:
        lim.reserve(P1, 301)
    assert e.value.code == "quota_exceeded" and e.value.status == 429
    assert e.value.retry_after_s == seconds_to_utc_midnight(clock.wall())
    lim.reserve(P1, 300)  # exactly at the limit is allowed


def test_refund_makes_room_again():
    lim, _ = make(P1_TOKENS_PER_DAY="1000")
    r = lim.reserve(P1, 900)
    r.settle(0)
    lim.reserve(P1, 900)


def test_quota_resets_at_the_utc_day_boundary_and_settles_against_the_original_day():
    lim, clock = make(P1_TOKENS_PER_DAY="1000")
    clock._wall_offset = 86400 * 100 - clock.now() + 86400 - 10  # 10 s before a UTC midnight
    day1 = utc_day(clock.wall())
    r = lim.reserve(P1, 1000)
    with pytest.raises(ApiError) as e:
        lim.reserve(P1, 1)
    assert e.value.retry_after_s == 10
    clock._now += 11
    assert utc_day(clock.wall()) != day1
    lim.reserve(P1, 1000)  # new day, fresh quota
    r.settle(40)  # yesterday's reservation settles to yesterday's row
    assert lim.tokens_used("k1", day1) == 40 and lim.tokens_used("k1") == 1000


def test_per_key_override_and_p0_default_unlimited():
    lim, _ = make(P1_TOKENS_PER_DAY="1000")
    lim.reserve(Identity("k3", "P1", "big", tokens_per_day=5000), 4000)
    lim.reserve(P0, 10**9)
    with pytest.raises(ApiError):
        lim.reserve(Identity("k4", "P1", "tiny", tokens_per_day=10), 11)


def test_requests_are_counted_per_day():
    lim, _ = make()
    lim.reserve(P1, 5)
    lim.reserve(P1, 5)
    row = lim.db.execute("SELECT requests, tokens FROM usage_daily WHERE key_id = 'k1'").fetchone()
    assert (row["requests"], row["tokens"]) == (2, 10)


def test_input_limit_message_keeps_the_form_the_web_page_reads():
    """trim.mjs (M1.5, FR-42) parses `input is N tokens; the P<n> input limit is M` out of this message."""
    import re

    lim, _ = make(P1_MAX_INPUT_TOKENS="100", P0_MAX_INPUT_TOKENS="200")
    for tier, n, m in (("P1", 101, 100), ("P0", 250, 200)):
        with pytest.raises(ApiError) as e:
            lim.check_input(tier, n)
        assert re.fullmatch(rf"input is {n} tokens; the {tier} input limit is {m}", e.value.message)
        assert e.value.param == "messages"
