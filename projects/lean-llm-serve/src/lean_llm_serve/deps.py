"""Small helpers shared by the route handlers."""

from __future__ import annotations

from starlette.requests import Request

from .auth import Identity, resolve_test_identity


def identity(request: Request) -> Identity:
    """Resolve the caller. Step 1 has only the test resolver; step 2 swaps in key lookup."""
    return resolve_test_identity(request.headers.get("authorization"))
