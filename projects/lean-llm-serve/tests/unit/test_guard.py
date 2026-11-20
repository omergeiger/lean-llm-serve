import asyncio

import pytest
from starlette.requests import Request

from lean_llm_serve.clock import FakeClock
from lean_llm_serve.errors import ApiError
from lean_llm_serve.guard import FailedAuthThrottle, check_content_length, read_body


def make(**kw):
    clock = FakeClock()
    return FailedAuthThrottle(clock, **kw), clock


def test_ten_failures_in_a_minute_block_the_ip_for_five_minutes():
    t, clock = make()
    for _ in range(9):
        t.record_failure("1.2.3.4")
    t.check("1.2.3.4")  # nine failures: still allowed
    t.record_failure("1.2.3.4")
    with pytest.raises(ApiError) as e:
        t.check("1.2.3.4")
    assert e.value.code == "rate_limit_exceeded" and e.value.status == 429 and e.value.retry_after_s == 300
    clock._now += 299
    with pytest.raises(ApiError) as e:
        t.check("1.2.3.4")
    assert e.value.retry_after_s == 1
    clock._now += 2
    t.check("1.2.3.4")  # cooldown over


def test_other_ips_are_unaffected():
    t, _ = make()
    for _ in range(10):
        t.record_failure("1.2.3.4")
    t.check("5.6.7.8")


def test_failures_spread_over_more_than_a_minute_do_not_block():
    t, clock = make()
    for _ in range(30):
        t.record_failure("1.2.3.4")
        clock._now += 7  # about 8.5 failures per minute
    t.check("1.2.3.4")


def test_tracking_table_is_bounded():
    t, _ = make(max_tracked=50)
    for i in range(500):
        t.record_failure(f"10.0.{i // 250}.{i % 250}")
    assert len(t._failures) <= 50


def request_with(chunks, headers=()):
    sent = iter(chunks)

    async def receive():
        try:
            return {"type": "http.request", "body": next(sent), "more_body": True}
        except StopIteration:
            return {"type": "http.request", "body": b"", "more_body": False}

    return Request({"type": "http", "method": "POST", "headers": [(k.encode(), v.encode()) for k, v in headers]}, receive)


def test_declared_oversize_is_rejected_without_reading():
    req = request_with([b"x"], [("content-length", "2000")])
    with pytest.raises(ApiError) as e:
        check_content_length(req, 1000)
    assert e.value.code == "request_too_large" and e.value.status == 413


def test_bad_content_length_is_invalid_request():
    with pytest.raises(ApiError) as e:
        check_content_length(request_with([], [("content-length", "abc")]), 1000)
    assert e.value.code == "invalid_request"


def test_chunked_body_is_cut_off_at_the_cap():
    req = request_with([b"a" * 600, b"b" * 600])  # no Content-Length
    with pytest.raises(ApiError) as e:
        asyncio.run(read_body(req, 1000))
    assert e.value.code == "request_too_large"


def test_body_within_the_cap_is_returned_whole():
    assert asyncio.run(read_body(request_with([b"ab", b"cd"]), 4)) == b"abcd"


def test_blocked_table_is_bounded():
    t, _ = make(max_tracked=20, max_failures=1)
    for i in range(300):
        t.record_failure(f"10.1.{i // 250}.{i % 250}")
    assert len(t._blocked_until) <= 20
