"""`python -m lean_llm_serve`: validate config, then run uvicorn with the guard settings (S1)."""

from __future__ import annotations

import logging
import os
import sys

import uvicorn

from .app import create_app
from .config import ConfigError, load_settings


def main() -> int:
    try:
        settings = load_settings(os.environ)
        app = create_app(settings)
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2
    logging.basicConfig(level=settings.log_level.upper(), format="%(asctime)s %(levelname)s %(message)s")
    for w in settings.warnings:
        logging.getLogger("lean_llm_serve").warning(w)
    uvicorn.run(
        app,
        host=settings.listen_host,
        port=settings.listen_port,
        timeout_keep_alive=5,
        limit_concurrency=64,
        access_log=False,
        log_level=settings.log_level,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
