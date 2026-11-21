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


def main() -> int:
    try:
        settings = load_settings(os.environ)
        app = create_app(settings, admin_socket=admin_socket_path(settings))
    except ConfigError as exc:
        print(exc, file=sys.stderr)
        return 2
    if settings.tls_mode != "off":
        # TLS serving lands in build step 10. Until then refuse rather than carry keys in plaintext.
        print("TLS_MODE=" + settings.tls_mode + " is not implemented yet (build step 10); "
              "use TLS_MODE=off with a loopback LISTEN_HOST", file=sys.stderr)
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
