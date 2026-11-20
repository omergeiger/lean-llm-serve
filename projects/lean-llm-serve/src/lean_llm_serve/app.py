"""Starlette app factory: wires settings, clock, engine and scheduler."""

from __future__ import annotations

import logging
import os

from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from .api.chat import chat_completions
from .api.health import healthz
from .api.models import list_models
from .auth import KeyStore
from .clock import Clock, RealClock
from .config import ConfigError, Settings
from .engine.base import Engine
from .engine.mock import MockEngine
from .errors import ApiError
from .guard import FailedAuthThrottle
from .limits import Limits
from .scheduler import Scheduler, SchedulerConfig
from .store import Store

log = logging.getLogger("lean_llm_serve")


def _error_response(err: ApiError) -> JSONResponse:
    return JSONResponse(err.body(), status_code=err.status, headers=err.headers())


async def _on_api_error(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, ApiError)
    return _error_response(exc)


async def _on_http_exception(request: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, HTTPException)
    if exc.status_code == 404:
        return _error_response(ApiError("not_found", "no such endpoint"))
    return _error_response(ApiError("invalid_request", exc.detail or "bad request"))


async def _on_unexpected(request: Request, exc: Exception) -> JSONResponse:
    # Class name only: never log bodies, headers or keys.
    log.error("unhandled_error type=%s", type(exc).__name__)
    return _error_response(ApiError("internal_error", "internal error"))


def database_path(settings: Settings) -> str:
    return os.path.join(os.path.expanduser(settings.data_dir), "lls.db")


def create_app(
    settings: Settings,
    *,
    engine: Engine | None = None,
    clock: Clock | None = None,
    store: Store | None = None,
) -> Starlette:
    if settings.auth_mode == "test" and not settings.test_mode:  # config already refuses; belt and braces
        raise ConfigError(["AUTH_MODE=test is only allowed when LLS_TEST_MODE=1"])
    clock = clock or RealClock()
    if store is None:
        # The test resolver has no keys, so its quota counters live in memory; real deployments use the file.
        store = Store.open(":memory:" if settings.auth_mode == "test" else database_path(settings))
    if engine is None:
        if settings.engine_host != "mock":
            raise ConfigError([f"ENGINE_HOST={settings.engine_host} is not implemented yet (build steps 4-6)"])
        engine = MockEngine(
            clock=clock,
            tokens_per_s=settings.mock_tokens_per_s,
            first_token_delay_s=settings.mock_first_token_delay_s,
        )
    app = Starlette(
        routes=[
            Route("/healthz", healthz, methods=["GET"]),
            Route("/v1/models", list_models, methods=["GET"]),
            Route("/v1/chat/completions", chat_completions, methods=["POST"]),
        ],
        exception_handlers={
            ApiError: _on_api_error,
            HTTPException: _on_http_exception,
            Exception: _on_unexpected,
        },
    )
    app.state.settings = settings
    app.state.clock = clock
    app.state.engine = engine
    app.state.store = store
    app.state.keys = KeyStore(store, clock, max_invited=settings.max_invited_keys)
    app.state.throttle = FailedAuthThrottle(clock)
    app.state.limits = Limits(settings, store, clock)
    app.state.scheduler = Scheduler(SchedulerConfig.from_settings(settings), clock)
    return app
