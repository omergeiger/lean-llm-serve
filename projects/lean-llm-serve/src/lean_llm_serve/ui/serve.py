"""Static routes for the web chat page (ADR-0008): a fixed file list, read once at startup, held in memory.

No path is ever resolved against the file system at request time. The handlers call no auth, throttle,
quota or store code, set no cookie, and only GET and HEAD are routed.
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from dataclasses import dataclass
from importlib import resources

from starlette.requests import Request
from starlette.responses import Response
from starlette.routing import Route

from ..config import ConfigError
from ..errors import ApiError

FILES = (
    "index.html",
    "app.css",
    "app.mjs",
    "api.mjs",
    "sse.mjs",
    "errors.mjs",
    "retry.mjs",
    "trim.mjs",
    "markdown.mjs",
    "conversation.mjs",
    "icon.svg",
)
CONTENT_TYPES = {
    ".html": "text/html; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
}
PLACEHOLDER = b"__P0_CONTENT_DAYS__"

CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; "
    "object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'; "
    "require-trusted-types-for 'script'; trusted-types 'none'"
)
NOSNIFF = "nosniff"
PERMISSIONS_POLICY = "camera=(), microphone=(), geolocation=(), payment=()"
REFERRER_POLICY = "no-referrer"
FRAME_OPTIONS = "DENY"
COOP = "same-origin"
CORP = "same-origin"
CACHE_CONTROL = "no-cache"

SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": NOSNIFF,
    "Permissions-Policy": PERMISSIONS_POLICY,
    "Referrer-Policy": REFERRER_POLICY,
    "X-Frame-Options": FRAME_OPTIONS,
    "Cross-Origin-Opener-Policy": COOP,
    "Cross-Origin-Resource-Policy": CORP,
    "Cache-Control": CACHE_CONTROL,
}


@dataclass(frozen=True)
class Asset:
    body: bytes
    content_type: str
    etag: str  # quoted, as sent


def _read_packaged(name: str) -> bytes:
    return (resources.files("lean_llm_serve.ui") / "static" / name).read_bytes()


def build_assets(p0_days: int, read: Callable[[str], bytes] = _read_packaged) -> dict[str, Asset]:
    """Read every listed file once. Startup errors (ConfigError) name the file or the placeholder problem."""
    assets: dict[str, Asset] = {}
    for name in FILES:
        try:
            body = read(name)
        except OSError:
            raise ConfigError([f"UI file missing: ui/static/{name}"]) from None
        if name == "index.html":
            if body.count(PLACEHOLDER) != 1:
                raise ConfigError(["ui/static/index.html: must contain exactly one __P0_CONTENT_DAYS__ placeholder"])
            body = body.replace(PLACEHOLDER, str(p0_days).encode())  # R-S-2: the configured P0 content days
        etag = '"' + hashlib.sha256(body).hexdigest()[:16] + '"'
        assets[name] = Asset(body, CONTENT_TYPES[name[name.rindex(".") :]], etag)
    return assets


def _handler(asset: Asset):
    async def serve(request: Request) -> Response:
        headers = {**SECURITY_HEADERS, "ETag": asset.etag, "Content-Type": asset.content_type}
        if asset.etag in (v.strip().removeprefix("W/") for v in request.headers.get("if-none-match", "").split(",")):
            return Response(status_code=304, headers=headers)
        if request.method == "HEAD":
            return Response(status_code=200, headers={**headers, "Content-Length": str(len(asset.body))})
        return Response(asset.body, headers=headers)

    return serve


async def _not_found(request: Request) -> Response:
    raise ApiError("not_found", "no such endpoint")  # same JSON 404 as every unknown path (R-S-10)


def ui_routes(p0_days: int, read: Callable[[str], bytes] = _read_packaged) -> list[Route]:
    assets = build_assets(p0_days, read)
    routes = [Route("/chat", _handler(assets["index.html"]), methods=["GET"])]  # Starlette adds HEAD
    routes += [Route(f"/chat/{name}", _handler(a), methods=["GET"]) for name, a in assets.items()]
    # Anything else under /chat/ (including "/chat/") is the plain 404, never a redirect.
    routes.append(Route("/chat/{rest:path}", _not_found))
    return routes
