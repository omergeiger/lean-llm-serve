"""`__main__` passes the guard settings to uvicorn (AD-64: forwarded headers are never trusted)."""

from __future__ import annotations

import uvicorn

from lean_llm_serve import __main__ as entry


def test_uvicorn_ignores_forwarded_headers_even_if_forwarded_allow_ips_is_set(monkeypatch, tmp_path):
    for k, v in {
        "LLS_TEST_MODE": "1",
        "DEPLOYMENT_ID": "test-1",
        "ENGINE_HOST": "mock",
        "ALERT_SENDER": "mock",
        "AUTH_MODE": "test",
        "TLS_MODE": "off",
        "DATA_DIR": str(tmp_path),
        "FORWARDED_ALLOW_IPS": "*",
    }.items():
        monkeypatch.setenv(k, v)
    seen: list[uvicorn.Config] = []
    monkeypatch.setattr(uvicorn.Server, "run", lambda self, *a, **kw: seen.append(self.config))
    assert entry.main() == 0
    (config,) = seen
    assert config.proxy_headers is False
    assert config.limit_concurrency == 64
