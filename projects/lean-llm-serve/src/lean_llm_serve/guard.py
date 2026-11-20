"""Pre-auth protection (S1, NFR-13): body cap and a per-IP failed-auth throttle.

Standard library only, in memory. The IP is the socket peer address; forwarded headers are
ignored because the gateway terminates TLS itself and nothing in front of it is trusted.
"""

from __future__ import annotations

import math
from collections import deque

from starlette.requests import Request

from .clock import Clock
from .errors import ApiError


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def check_content_length(request: Request, limit: int) -> None:
    """Cheap pre-auth rejection of an oversized declared body; the body is not read."""
    raw = request.headers.get("content-length")
    if raw is not None:
        try:
            declared = int(raw)
        except ValueError:
            raise ApiError("invalid_request", "invalid Content-Length") from None
        if declared > limit:
            raise ApiError("request_too_large", f"request body exceeds {limit} bytes")


async def read_body(request: Request, limit: int) -> bytes:
    """Read the body, stopping as soon as it passes `limit` (covers chunked uploads)."""
    check_content_length(request, limit)
    chunks: list[bytes] = []
    size = 0
    async for chunk in request.stream():
        size += len(chunk)
        if size > limit:
            raise ApiError("request_too_large", f"request body exceeds {limit} bytes")
        chunks.append(chunk)
    return b"".join(chunks)


class FailedAuthThrottle:
    """`max_failures` failed authentications within `window_s` block that IP for `block_s`."""

    def __init__(
        self,
        clock: Clock,
        *,
        max_failures: int = 10,
        window_s: float = 60.0,
        block_s: float = 300.0,
        max_tracked: int = 10_000,
    ) -> None:
        self.clock = clock
        self.max_failures = max_failures
        self.window_s = window_s
        self.block_s = block_s
        self.max_tracked = max_tracked
        self._failures: dict[str, deque[float]] = {}
        self._blocked_until: dict[str, float] = {}

    def check(self, ip: str) -> None:
        """Raise `rate_limit_exceeded` while `ip` is in cooldown."""
        until = self._blocked_until.get(ip)
        if until is None:
            return
        now = self.clock.now()
        if now >= until:
            del self._blocked_until[ip]
            return
        raise ApiError(
            "rate_limit_exceeded",
            "too many failed authentication attempts; try again later",
            retry_after_s=max(1, math.ceil(until - now)),
        )

    def record_failure(self, ip: str) -> None:
        now = self.clock.now()
        if ip not in self._failures and len(self._failures) >= self.max_tracked:
            self._prune(now)
        window = self._failures.setdefault(ip, deque())
        window.append(now)
        while window and window[0] <= now - self.window_s:
            window.popleft()
        if len(window) >= self.max_failures:
            if len(self._blocked_until) >= self.max_tracked:
                self._prune(now)  # blocked entries must stay bounded too (many source addresses)
            self._blocked_until[ip] = now + self.block_s
            del self._failures[ip]

    def _prune(self, now: float) -> None:
        for ip in [i for i, w in self._failures.items() if not w or w[-1] <= now - self.window_s]:
            del self._failures[ip]
        for ip in [i for i, t in self._blocked_until.items() if t <= now]:
            del self._blocked_until[ip]
        while len(self._failures) >= self.max_tracked:  # still full: drop the oldest entry
            del self._failures[next(iter(self._failures))]
        while len(self._blocked_until) >= self.max_tracked:
            del self._blocked_until[next(iter(self._blocked_until))]
