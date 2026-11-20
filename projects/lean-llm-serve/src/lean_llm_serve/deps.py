"""Small helpers shared by the route handlers."""

from __future__ import annotations

from starlette.requests import Request

from .auth import Identity, resolve_test_identity
from .errors import ApiError
from .guard import client_ip


def identity(request: Request) -> Identity:
    """Throttle check, then authenticate. A failed authentication counts against the IP."""
    st = request.app.state
    ip = client_ip(request)
    st.throttle.check(ip)
    header = request.headers.get("authorization")
    try:
        if st.settings.auth_mode == "test":
            return resolve_test_identity(header)
        return st.keys.resolve(header)
    except ApiError as exc:
        if exc.code == "unauthenticated":
            st.throttle.record_failure(ip)
        raise
