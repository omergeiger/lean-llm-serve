"""Identity and the step-1 test-only resolver.

The resolver accepts `Authorization: Bearer p0:<name>` or `p1:<name>`. It exists only
when AUTH_MODE=test, which config refuses unless LLS_TEST_MODE=1 (AD-4). Real
key lookup (SHA-256 hashes in SQLite) replaces it in step 2.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

from .errors import ApiError

Tier = Literal["P0", "P1"]
_TEST_TOKEN = re.compile(r"(p0|p1):([A-Za-z0-9_-]{1,32})")


@dataclass(frozen=True)
class Identity:
    key_id: str
    tier: Tier
    name: str


def resolve_test_identity(authorization: str | None) -> Identity:
    if not authorization or not authorization.startswith("Bearer "):
        raise ApiError("unauthenticated", "missing or malformed Authorization header")
    m = _TEST_TOKEN.fullmatch(authorization[len("Bearer ") :].strip())
    if not m:
        raise ApiError("unauthenticated", "invalid API key")
    tier = "P0" if m.group(1) == "p0" else "P1"
    return Identity(key_id=m.group(2), tier=tier, name=m.group(2))
