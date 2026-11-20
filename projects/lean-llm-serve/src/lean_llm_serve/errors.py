"""Error codes (FR-8) and the OpenAI-style error body.

Every error response has the shape
    {"error": {"message", "type", "code", "param", "retry_after_s"?}}
and a Retry-After header for rate-limit, quota, queue, warming and budget codes.
"""

from __future__ import annotations

# code -> (http status, OpenAI-style type)
ERROR_CODES: dict[str, tuple[int, str]] = {
    "unauthenticated": (401, "authentication_error"),
    "forbidden": (403, "permission_error"),
    "invalid_request": (400, "invalid_request_error"),
    "unsupported_feature": (400, "invalid_request_error"),
    "request_too_large": (413, "invalid_request_error"),
    "not_found": (404, "invalid_request_error"),
    "quota_exceeded": (429, "rate_limit_error"),
    "rate_limit_exceeded": (429, "rate_limit_error"),
    "queue_full": (429, "rate_limit_error"),
    "queue_wait_timeout": (503, "server_error"),
    "model_warming": (503, "server_error"),
    "generation_timeout": (504, "server_error"),
    "structured_output_failed": (502, "server_error"),
    "budget_cap_reached": (429, "rate_limit_error"),
    "internal_error": (500, "server_error"),
}

# Codes that must carry a retry-after hint (FR-8).
RETRY_CODES = frozenset(
    {
        "quota_exceeded",
        "rate_limit_exceeded",
        "queue_full",
        "queue_wait_timeout",
        "model_warming",
        "budget_cap_reached",
    }
)


class ApiError(Exception):
    def __init__(
        self,
        code: str,
        message: str,
        *,
        param: str | None = None,
        retry_after_s: int | None = None,
    ) -> None:
        if code not in ERROR_CODES:
            raise ValueError(f"unknown error code {code!r}")
        if code in RETRY_CODES and retry_after_s is None:
            raise ValueError(f"error code {code!r} requires retry_after_s")
        super().__init__(message)
        self.code = code
        self.message = message
        self.param = param
        self.retry_after_s = retry_after_s

    @property
    def status(self) -> int:
        return ERROR_CODES[self.code][0]

    def body(self) -> dict:
        err: dict = {
            "message": self.message,
            "type": ERROR_CODES[self.code][1],
            "code": self.code,
            "param": self.param,
        }
        if self.retry_after_s is not None:
            err["retry_after_s"] = self.retry_after_s
        return {"error": err}

    def headers(self) -> dict[str, str]:
        if self.retry_after_s is None:
            return {}
        return {"Retry-After": str(self.retry_after_s)}
