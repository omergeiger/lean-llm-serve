"""Identity and API keys (ADR-0003 option A).

Keys are `lls_` + 32 random bytes (urlsafe base64), shown once, stored as SHA-256 plus an
8-character prefix for operator display. A 256-bit random secret needs no salt or slow hash.
Lookups are cached for 30 s, so a revoke made by the `lls` CLI (another process) takes
effect within 30 s, inside the FR-11 limit of 60 s. A key, valid or not, is never logged
or echoed in an error.

The step-1 test resolver (`Bearer p0:<name>` / `p1:<name>`) survives for the test suite only:
it is reachable solely with AUTH_MODE=test, which config refuses unless LLS_TEST_MODE=1,
and `create_app` re-checks that.
"""

from __future__ import annotations

import hashlib
import json
import re
import secrets
from dataclasses import dataclass
from typing import Any, Literal

from .clock import Clock
from .errors import ApiError
from .store import Store

Tier = Literal["P0", "P1"]
KEY_PREFIX = "lls_"
NAME_RE = re.compile(r"[A-Za-z0-9_-]{1,32}")
_KEY_RE = re.compile(r"lls_[A-Za-z0-9_-]{43}")  # 32 bytes -> 43 urlsafe chars
_TEST_TOKEN = re.compile(r"(p0|p1):([A-Za-z0-9_-]{1,32})")
CACHE_TTL_S = 30.0


@dataclass(frozen=True)
class Identity:
    key_id: str
    tier: Tier
    name: str
    req_per_min: int | None = None  # per-key quota overrides (FR-21); None = tier default
    tokens_per_day: int | None = None


class KeyManagementError(Exception):
    """Operator-facing key management failure (message is safe to print)."""


def hash_key(secret: str) -> str:
    return hashlib.sha256(secret.encode()).hexdigest()


def new_secret() -> str:
    return KEY_PREFIX + secrets.token_urlsafe(32)


def bearer_token(authorization: str | None) -> str:
    """Extract the token or raise `unauthenticated`. Never echoes the header."""
    if not authorization:
        raise ApiError("unauthenticated", "missing or malformed Authorization header")
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise ApiError("unauthenticated", "missing or malformed Authorization header")
    return token.strip()


def resolve_test_identity(authorization: str | None) -> Identity:
    m = _TEST_TOKEN.fullmatch(bearer_token(authorization))
    if not m:
        raise ApiError("unauthenticated", "invalid API key")
    tier = "P0" if m.group(1) == "p0" else "P1"
    return Identity(key_id=m.group(2), tier=tier, name=m.group(2))


class KeyStore:
    def __init__(self, store: Store, clock: Clock, *, max_invited: int = 10, cache_ttl_s: float = CACHE_TTL_S) -> None:
        self.db = store.conn
        self.clock = clock
        self.max_invited = max_invited
        self.cache_ttl_s = cache_ttl_s
        self._cache: dict[str, tuple[float, Identity]] = {}  # positive hits only: bounded by key count

    # -- request path ------------------------------------------------------------------

    def resolve(self, authorization: str | None) -> Identity:
        token = bearer_token(authorization)
        if not _KEY_RE.fullmatch(token):
            raise ApiError("unauthenticated", "invalid API key")
        h = hash_key(token)
        now = self.clock.now()
        hit = self._cache.get(h)
        if hit and hit[0] > now:
            return hit[1]
        row = self.db.execute(
            "SELECT id, name, tier, req_per_min, tokens_per_day FROM keys WHERE key_hash = ? AND revoked_at IS NULL",
            (h,),
        ).fetchone()
        if row is None:
            self._cache.pop(h, None)
            raise ApiError("unauthenticated", "invalid API key")
        ident = Identity(row["id"], row["tier"], row["name"], row["req_per_min"], row["tokens_per_day"])
        self._cache[h] = (now + self.cache_ttl_s, ident)
        return ident

    # -- operator path (CLI) -----------------------------------------------------------

    def _audit(self, action: str, detail: dict[str, Any]) -> None:
        self.db.execute(
            "INSERT INTO audit (ts, actor, action, detail) VALUES (?, 'cli', ?, ?)",
            (int(self.clock.wall()), action, json.dumps(detail, sort_keys=True)),
        )

    def create(
        self, name: str, tier: Tier, *, req_per_min: int | None = None, tokens_per_day: int | None = None
    ) -> tuple[str, str]:
        """Create a key. Returns (key_id, secret); the secret is not recoverable afterwards."""
        if not NAME_RE.fullmatch(name):
            raise KeyManagementError("name must be 1-32 characters of [A-Za-z0-9_-]")
        if tier not in ("P0", "P1"):
            raise KeyManagementError("tier must be P0 or P1")
        for label, v in (("req-per-min", req_per_min), ("tokens-per-day", tokens_per_day)):
            if v is not None and v < 0:
                raise KeyManagementError(f"{label} must be 0 or more")
        if self.db.execute("SELECT 1 FROM keys WHERE name = ?", (name,)).fetchone():
            raise KeyManagementError(f"a key named {name!r} already exists")
        if tier == "P1":
            active = self.db.execute("SELECT COUNT(*) FROM keys WHERE tier = 'P1' AND revoked_at IS NULL").fetchone()[0]
            if active >= self.max_invited:
                raise KeyManagementError(
                    f"already {active} active invited keys (MAX_INVITED_KEYS={self.max_invited}); "
                    "revoke one or raise MAX_INVITED_KEYS (at most 100)"
                )
        secret, key_id = new_secret(), secrets.token_hex(6)
        self.db.execute(
            "INSERT INTO keys (id, name, tier, key_hash, prefix, req_per_min, tokens_per_day, created_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (key_id, name, tier, hash_key(secret), secret[:8], req_per_min, tokens_per_day, int(self.clock.wall())),
        )
        self._audit("key_create", {"id": key_id, "name": name, "tier": tier})
        return key_id, secret

    def _row(self, ref: str) -> Any:
        # name wins over id, so a key named like another key's id cannot redirect a revoke
        row = (
            self.db.execute("SELECT * FROM keys WHERE name = ?", (ref,)).fetchone()
            or self.db.execute("SELECT * FROM keys WHERE id = ?", (ref,)).fetchone()
        )
        if row is None:
            raise KeyManagementError(f"no key named {ref!r}")
        return row

    def list(self) -> list[dict[str, Any]]:
        rows = self.db.execute(
            "SELECT id, name, tier, prefix, req_per_min, tokens_per_day, created_at, revoked_at "
            "FROM keys ORDER BY created_at, name"
        ).fetchall()
        return [dict(r) for r in rows]

    def set_quota(self, ref: str, *, req_per_min: int | None = None, tokens_per_day: int | None = None) -> None:
        row = self._row(ref)
        if req_per_min is None and tokens_per_day is None:
            raise KeyManagementError("nothing to change: give --req-per-min and/or --tokens-per-day")
        rpm = row["req_per_min"] if req_per_min is None else req_per_min
        tpd = row["tokens_per_day"] if tokens_per_day is None else tokens_per_day
        if (rpm is not None and rpm < 0) or (tpd is not None and tpd < 0):
            raise KeyManagementError("quotas must be 0 or more")
        self.db.execute("UPDATE keys SET req_per_min = ?, tokens_per_day = ? WHERE id = ?", (rpm, tpd, row["id"]))
        self._audit("key_set", {"id": row["id"], "name": row["name"], "req_per_min": rpm, "tokens_per_day": tpd})

    def revoke(self, ref: str) -> None:
        row = self._row(ref)
        if row["revoked_at"] is not None:
            raise KeyManagementError(f"key {row['name']!r} is already revoked")
        self.db.execute("UPDATE keys SET revoked_at = ? WHERE id = ?", (int(self.clock.wall()), row["id"]))
        self._audit("key_revoke", {"id": row["id"], "name": row["name"]})
        self._cache.clear()  # same-process lookups see it at once; other processes within the TTL

    def export(self) -> list[dict[str, Any]]:
        """Names, tiers and hashes only (T16 key-hash backup); secrets are never stored."""
        rows = self.db.execute(
            "SELECT name, tier, key_hash, prefix, req_per_min, tokens_per_day, created_at, revoked_at FROM keys ORDER BY name"
        ).fetchall()
        return [dict(r) for r in rows]
