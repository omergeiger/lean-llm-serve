"""FR-7 token limits and FR-21 per-key quotas (requests/min, tokens/day).

- Input and output token limits are per tier and checked before the request is queued.
- requests/min: in-memory sliding window (a restart resets it; acceptable for a rate limit).
- tokens/day: persisted per key and UTC day in `usage_daily`. Admission reserves
  `prompt + max_tokens`; when the request ends the reservation is settled to the tokens
  actually used. Settling is one-shot and happens against the reservation's own day.
A key's own override beats the tier default; P0 has no default quota.
"""

from __future__ import annotations

import math
import time
from collections import defaultdict, deque
from typing import Any

from .auth import Identity, Tier
from .clock import Clock
from .errors import ApiError
from .store import Store

_DAY_S = 86400


def utc_day(wall: float) -> str:
    return time.strftime("%Y-%m-%d", time.gmtime(wall))


def seconds_to_utc_midnight(wall: float) -> int:
    return max(1, math.ceil(_DAY_S - (wall % _DAY_S)))


class Reservation:
    def __init__(self, limits: Limits, key_id: str, day: str, reserved: int) -> None:
        self._limits, self.key_id, self.day, self.reserved = limits, key_id, day, reserved
        self._settled = False

    def settle(self, actual_tokens: int) -> None:
        """Replace the reservation with the tokens actually used (0 = full refund). Idempotent."""
        if self._settled:
            return
        self._settled = True
        self._limits._adjust(self.key_id, self.day, max(0, actual_tokens) - self.reserved)


class Limits:
    def __init__(self, settings: Any, store: Store, clock: Clock) -> None:
        self.db = store.conn
        self.clock = clock
        self.max_input: dict[Tier, int] = {"P0": settings.p0_max_input_tokens, "P1": settings.p1_max_input_tokens}
        self.max_output: dict[Tier, int] = {"P0": settings.p0_max_output_tokens, "P1": settings.p1_max_output_tokens}
        self.default_rpm: dict[Tier, int | None] = {"P0": None, "P1": settings.p1_requests_per_min}
        self.default_tpd: dict[Tier, int | None] = {"P0": None, "P1": settings.p1_tokens_per_day}
        self._recent: dict[str, deque[float]] = defaultdict(deque)

    def check_input(self, tier: Tier, input_tokens: int) -> None:
        limit = self.max_input[tier]
        if input_tokens > limit:
            raise ApiError(
                "request_too_large", f"input is {input_tokens} tokens; the {tier} input limit is {limit}", param="messages"
            )

    def check_rate(self, ident: Identity) -> None:
        limit = ident.req_per_min if ident.req_per_min is not None else self.default_rpm[ident.tier]
        if limit is None:
            return
        now = self.clock.now()
        recent = self._recent[ident.key_id]
        while recent and recent[0] <= now - 60:
            recent.popleft()
        if len(recent) >= limit:
            raise ApiError(
                "rate_limit_exceeded",
                f"request rate limit of {limit} per minute reached",
                retry_after_s=max(1, math.ceil(recent[0] + 60 - now)),
            )
        recent.append(now)

    def reserve(self, ident: Identity, tokens: int) -> Reservation:
        """Check the daily quota and reserve `tokens`; raises `quota_exceeded` with the reset time."""
        wall = self.clock.wall()
        day = utc_day(wall)
        limit = ident.tokens_per_day if ident.tokens_per_day is not None else self.default_tpd[ident.tier]
        if limit is not None:
            row = self.db.execute("SELECT tokens FROM usage_daily WHERE key_id = ? AND day = ?", (ident.key_id, day)).fetchone()
            used = row["tokens"] if row else 0
            if used + tokens > limit:
                raise ApiError(
                    "quota_exceeded",
                    f"daily token quota of {limit} would be exceeded; resets at 00:00 UTC",
                    retry_after_s=seconds_to_utc_midnight(wall),
                )
        self.db.execute(
            "INSERT INTO usage_daily (key_id, day, requests, tokens) VALUES (?, ?, 1, ?)"
            " ON CONFLICT (key_id, day) DO UPDATE SET requests = requests + 1, tokens = tokens + excluded.tokens",
            (ident.key_id, day, tokens),
        )
        return Reservation(self, ident.key_id, day, tokens)

    def _adjust(self, key_id: str, day: str, delta: int) -> None:
        if delta:
            self.db.execute(
                "UPDATE usage_daily SET tokens = MAX(0, tokens + ?) WHERE key_id = ? AND day = ?", (delta, key_id, day)
            )

    def tokens_used(self, key_id: str, day: str | None = None) -> int:
        day = day or utc_day(self.clock.wall())
        row = self.db.execute("SELECT tokens FROM usage_daily WHERE key_id = ? AND day = ?", (key_id, day)).fetchone()
        return row["tokens"] if row else 0
