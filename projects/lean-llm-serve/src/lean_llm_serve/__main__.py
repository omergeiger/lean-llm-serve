"""`python -m lean_llm_serve`: validate config, then run uvicorn with the guard settings (S1).

Local run (see .env.example): `.venv/bin/python -m lean_llm_serve` after
`.venv/bin/python -m pip install -e . --no-deps`.
"""

from __future__ import annotations

import logging
import os
import sys

import uvicorn

from .app import admin_socket_path, create_app
from .config import ConfigError, load_settings
from .tlsreload import TLSError, build_reloader


def main() -> int:
    try:
        settings = load_settings(os.environ)
        app = create_app(settings, admin_socket=admin_socket_path(settings))
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2
    logging.basicConfig(level=settings.log_level.upper(), format="%(asctime)s %(levelname)s %(message)s")
    for w in settings.warnings:
        logging.getLogger("lean_llm_serve").warning(w)
    try:
        reloader = build_reloader(settings)  # fails closed on a bad cert/key (S4)
    except TLSError as exc:
        print(exc, file=sys.stderr)
        return 2
    config = uvicorn.Config(
        app,
        host=settings.listen_host,
        port=settings.listen_port,
        timeout_keep_alive=5,
        limit_concurrency=64,
        access_log=False,
        log_level=settings.log_level,
        # The live context is reloaded in place by the watcher, so renewals need no restart.
        ssl_context_factory=(lambda _cfg, _default: reloader.context) if reloader else None,
    )
    if reloader:
        reloader.start_watcher()
    uvicorn.Server(config).run()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
