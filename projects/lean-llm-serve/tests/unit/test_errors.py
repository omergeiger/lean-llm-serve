import pytest

from lean_llm_serve.errors import ERROR_CODES, RETRY_CODES, ApiError

FR8_MINIMUM = {
    "unauthenticated",
    "forbidden",
    "invalid_request",
    "unsupported_feature",
    "quota_exceeded",
    "queue_full",
    "queue_wait_timeout",
    "model_warming",
    "generation_timeout",
    "structured_output_failed",
    "budget_cap_reached",
    "internal_error",
}


def test_all_fr8_codes_exist():
    assert FR8_MINIMUM <= set(ERROR_CODES)


def test_openai_shape_and_retry_header():
    e = ApiError("queue_full", "full", retry_after_s=7)
    assert e.status == 429
    assert e.body() == {
        "error": {"message": "full", "type": "rate_limit_error", "code": "queue_full", "param": None, "retry_after_s": 7}
    }
    assert e.headers() == {"Retry-After": "7"}


@pytest.mark.parametrize("code", sorted(RETRY_CODES))
def test_retry_codes_require_a_hint(code):
    with pytest.raises(ValueError):
        ApiError(code, "x")


def test_unknown_code_rejected():
    with pytest.raises(ValueError):
        ApiError("nope", "x")
