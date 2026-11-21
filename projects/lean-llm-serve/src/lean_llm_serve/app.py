"""Starlette app factory: wires settings, clock, engine and scheduler."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
import re
from collections.abc import AsyncIterator
from typing import Any

from starlette.applications import Starlette
from starlette.exceptions import HTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route

from . import admin_socket as admin_socket_mod
from .alerts import Alerts, Sender, build_alerts
from .api.admin import admin_usage
from .api.chat import chat_completions
from .api.health import healthz, readyz
from .api.models import list_models
from .auth import KeyStore
from .clock import Clock, RealClock
from .config import ConfigError, Settings, read_secret_file
from .cost import Budget, BudgetConfig, budget_loop
from .engine.base import Engine
from .engine.llamacpp import LlamaCppEngine
from .engine.mock import MockEngine
from .enginehost.lifecycle import HostConfig, HostController
from .enginehost.runpod import RunPodHost
from .enginehost.static import StaticHost
from .errors import ApiError
from .guard import FailedAuthThrottle
from .limits import Limits
from .scheduler import Scheduler, SchedulerConfig
from .store import Store
from .store.retention import sweep_loop
from .ui.serve import ui_routes
from .wakes import WakeLedger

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


def _log_host_event(name: str, fields: dict[str, Any]) -> None:
    """Allow-listed host events only: ids, tier and cause, never content or secrets."""
    if name == "wake_started":
        log.info(
            "wake_started wake_id=%s cause=%s key_id=%s tier=%s",
            fields.get("wake_id"),
            fields.get("cause"),
            fields.get("key_id"),
            fields.get("tier"),
        )


def database_path(settings: Settings) -> str:
    return os.path.join(os.path.expanduser(settings.data_dir), "lls.db")


def admin_socket_path(settings: Settings) -> str:
    return os.path.join(os.path.expanduser(settings.data_dir), "admin.sock")


_IMAGE_DIGEST_RE = re.compile(r"[a-z0-9][a-z0-9./_:-]*@sha256:[0-9a-f]{64}")
_SHA256_RE = re.compile(r"[0-9a-f]{64}")


def build_engine_and_host(settings: Settings, clock: Clock, ledger: WakeLedger | None = None) -> tuple[Engine, Any]:
    """Engine adapter plus the host that powers it, from ENGINE_HOST (mock | static | runpod)."""
    if settings.engine_host == "mock":
        engine = MockEngine(
            clock=clock,
            tokens_per_s=settings.mock_tokens_per_s,
            first_token_delay_s=settings.mock_first_token_delay_s,
        )
        return engine, StaticHost(engine)
    if settings.engine_host == "static":
        key = read_secret_file(settings.engine_api_key_file, "ENGINE_API_KEY_FILE") if settings.engine_api_key_file else ""
        llama = LlamaCppEngine(base_url=settings.engine_url, api_key=key, clock=clock)
        return llama, StaticHost(llama)
    required = ("RUNPOD_API_KEY_FILE", "RUNPOD_NETWORK_VOLUME_ID", "ENGINE_IMAGE", "MODEL_HF_REPO", "MODEL_FILE", "MODEL_SHA256")
    errors = [f"{v}: required when ENGINE_HOST=runpod" for v in required if not getattr(settings, v.lower())]
    # Fail at startup, not after a billed wake: the pod start script refuses the same malformed values (T20, S20).
    if settings.engine_image and not _IMAGE_DIGEST_RE.fullmatch(settings.engine_image):
        errors.append("ENGINE_IMAGE: must be pinned by digest (repo@sha256:<64 hex>), never a tag")
    if settings.model_sha256 and not _SHA256_RE.fullmatch(settings.model_sha256):
        errors.append("MODEL_SHA256: must be 64 lowercase hex characters")
    if errors:
        raise ConfigError(errors)
    llama = LlamaCppEngine(clock=clock)  # unbound until a wake succeeds
    runpod = RunPodHost(
        read_secret_file(settings.runpod_api_key_file, "RUNPOD_API_KEY_FILE"),
        image=settings.engine_image,
        network_volume_id=settings.runpod_network_volume_id,
        gpu_types=settings.engine_gpu_types,
        extra_env={
            "MODEL_SHA256": settings.model_sha256,
            "MODEL_HF_REPO": settings.model_hf_repo,
            "MODEL_FILE": settings.model_file,
        },
    )
    cfg = HostConfig.from_settings(settings)
    return llama, HostController(runpod, llama, clock, cfg, on_event=_log_host_event, ledger=ledger)


def create_app(
    settings: Settings,
    *,
    engine: Engine | None = None,
    clock: Clock | None = None,
    store: Store | None = None,
    host: Any = None,
    admin_socket: str | None = None,
    alert_sender: Sender | None = None,
) -> Starlette:
    """`admin_socket`: path of the local admin Unix socket (the CLI power and budget channel); None disables it."""
    if settings.auth_mode == "test" and not settings.test_mode:  # config already refuses; belt and braces
        raise ConfigError(["AUTH_MODE=test is only allowed when LLS_TEST_MODE=1"])
    clock = clock or RealClock()
    if store is None:
        # The test resolver has no keys, so its quota counters live in memory; real deployments use the file.
        store = Store.open(":memory:" if settings.auth_mode == "test" else database_path(settings))
    ledger = WakeLedger(store, clock, settings.retention)
    if engine is None:
        engine, built_host = build_engine_and_host(settings, clock, ledger)
        host = host or built_host
    host = host or StaticHost(engine)  # injected engine without a host: always ready
    budget = Budget(store, clock, BudgetConfig.from_settings(settings))
    alerts: Alerts = build_alerts(settings, store, clock, alert_sender)  # S22: a lax password file fails startup
    budget.on_stage = alerts.on_stage
    scheduler = Scheduler(
        SchedulerConfig.from_settings(settings),
        clock,
        gate=host,
        on_done=lambda ident, secs: ledger.add_gpu_s(ident.key_id, secs),
    )
    if isinstance(host, HostController):
        host.running = lambda: scheduler.stats()["running"]
        host.p0_active = lambda: (
            scheduler.stats()["queued_p0"] > 0 or scheduler.stats()["running"] > scheduler.stats()["running_p1"]
        )
        host.budget = budget
        budget.on_cap = host.cap_reached
        if host.ledger is None:  # injected controller (tests): same store, same limits
            host.ledger = ledger
        if hasattr(engine, "on_lost"):
            engine.on_lost = host.host_lost

    def audit(action: str, detail: str) -> None:
        store.conn.execute(
            "INSERT INTO audit (ts, actor, action, detail) VALUES (?, 'cli', ?, ?)", (int(clock.wall()), action, detail)
        )

    @contextlib.asynccontextmanager
    async def lifespan(app: Starlette) -> AsyncIterator[None]:
        # Reap untracked hosts of this deployment (S16) in the background: terminate retries forever (S17)
        # and must not keep the service from starting. Pods this process creates are never reaped.
        async def reap() -> None:
            try:
                await host.reconcile()
            except Exception:
                log.warning("reconcile_failed")

        ledger.close_stale()  # wake rows left open by a dead process (the pod is reaped below)
        with contextlib.suppress(Exception):
            budget.evaluate()  # month rollover and cap_state at boot
        alerts.resume()  # unsent alert rows of this month (crash or failure before delivery)
        reaper = asyncio.ensure_future(reap())
        ticker = asyncio.ensure_future(budget_loop(budget, host, clock))
        admin_srv = None
        if admin_socket:
            try:
                admin_srv = await admin_socket_mod.serve(admin_socket, admin_socket_mod.commands(host, budget, alerts), audit)
            except OSError as exc:  # the gateway keeps serving; only the CLI power channel is missing
                log.error("admin_socket_failed type=%s", type(exc).__name__)
        sweeper = asyncio.ensure_future(sweep_loop(store.conn, settings.retention, clock))  # FR-24, AD-34
        try:
            yield
        finally:
            for t in (reaper, sweeper, ticker):
                t.cancel()
            await asyncio.gather(reaper, sweeper, ticker, return_exceptions=True)
            if admin_srv is not None:
                admin_srv.close()
                with contextlib.suppress(OSError):
                    os.unlink(admin_socket)  # type: ignore[arg-type]
            await alerts.close()
            await host.close()

    app = Starlette(
        routes=[
            Route("/healthz", healthz, methods=["GET"]),
            Route("/readyz", readyz, methods=["GET"]),
            Route("/v1/models", list_models, methods=["GET"]),
            Route("/admin/usage", admin_usage, methods=["GET"]),
            Route("/v1/chat/completions", chat_completions, methods=["POST"]),
            *(ui_routes(settings.retention["P0"][0]) if settings.ui_enabled else []),
        ],
        lifespan=lifespan,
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
    app.state.scheduler = scheduler
    app.state.ledger = ledger
    app.state.budget = budget
    app.state.alerts = alerts
    app.state.host = host
    return app
