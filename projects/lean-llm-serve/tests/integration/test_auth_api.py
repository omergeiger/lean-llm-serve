import logging

import pytest

from conftest import SyncClient, bearer, keys_app, make_settings
from lean_llm_serve.app import create_app
from lean_llm_serve.config import ConfigError, load_settings

BODY = {"messages": [{"role": "user", "content": "hello there"}]}
URL = "/v1/chat/completions"


@pytest.fixture
def setup():
    app, ks, clock = keys_app()
    return SyncClient(app), ks, clock


def test_valid_key_works_and_tier_comes_from_the_key_only(setup):
    c, ks, _ = setup
    _, p0 = ks.create("admin", "P0")
    _, p1 = ks.create("guest", "P1")
    r0 = c.post(URL, json=BODY, headers=bearer(p0))
    r1 = c.post(URL, json={**BODY, "tier": "P0", "priority": 0}, headers={**bearer(p1), "x-lls-tier": "P0"})
    assert (r0.status_code, r0.headers["x-lls-tier"]) == (200, "P0")
    assert (r1.status_code, r1.headers["x-lls-tier"]) == (200, "P1")


@pytest.mark.parametrize("path,method", [("/v1/models", "GET"), (URL, "POST")])
def test_every_endpoint_but_health_needs_a_key(setup, path, method):
    c, _, _ = setup
    r = c.request(method, path, json=BODY if method == "POST" else None)
    assert r.status_code == 401 and r.json()["error"]["code"] == "unauthenticated"
    assert c.get("/healthz").status_code == 200


def test_missing_bad_and_test_style_keys_are_401(setup):
    c, _, _ = setup
    for headers in ({}, {"Authorization": "Bearer nope"}, {"Authorization": "Bearer p0:admin"}, {"Authorization": "Basic x"}):
        assert c.post(URL, json=BODY, headers=headers).status_code == 401


def test_revoked_key_is_refused(setup):
    c, ks, _ = setup
    _, secret = ks.create("guest", "P1")
    assert c.get("/v1/models", headers=bearer(secret)).status_code == 200
    ks.revoke("guest")
    assert c.get("/v1/models", headers=bearer(secret)).status_code == 401


def test_key_never_appears_in_responses_or_logs(setup, caplog):
    c, ks, _ = setup
    _, secret = ks.create("guest", "P1")
    bad = "lls_" + "A" * 43
    with caplog.at_level(logging.DEBUG):
        for headers in (bearer(secret), bearer(bad)):
            r = c.post(URL, json=BODY, headers=headers)
            assert secret not in r.text and bad not in r.text and secret not in str(r.headers)
        c.post(URL, content=b"{not json", headers=bearer(secret))
    assert secret not in caplog.text and bad not in caplog.text


def test_ten_failures_then_even_a_valid_key_is_throttled_for_five_minutes(setup):
    c, ks, clock = setup
    _, secret = ks.create("guest", "P1")
    for _ in range(10):
        assert c.get("/v1/models", headers=bearer("lls_" + "B" * 43)).status_code == 401
    r = c.get("/v1/models", headers=bearer(secret))
    assert r.status_code == 429 and r.json()["error"]["code"] == "rate_limit_exceeded"
    assert int(r.headers["retry-after"]) == 300
    assert c.get("/healthz").status_code == 200  # liveness is not behind the guard
    clock._now += 301
    assert c.get("/v1/models", headers=bearer(secret)).status_code == 200


def test_successful_requests_do_not_count_toward_the_throttle(setup):
    c, ks, _ = setup
    _, secret = ks.create("guest", "P1", req_per_min=1000)
    for _ in range(30):
        assert c.get("/v1/models", headers=bearer(secret)).status_code == 200


def test_oversized_declared_body_is_413_before_auth_is_attempted(setup):
    c, _, _ = setup
    big = b"x" * (1024 * 1024 + 1)
    r = c.post(URL, content=big, headers={"Authorization": "Bearer junk"})
    assert r.status_code == 413 and r.json()["error"]["code"] == "request_too_large"


def test_oversized_chunked_body_is_413_for_a_valid_key(setup):
    c, ks, _ = setup
    _, secret = ks.create("admin", "P0")

    async def chunks():
        for _ in range(3):
            yield b"x" * 600_000

    r = c.post(URL, content=chunks(), headers=bearer(secret))  # no Content-Length: chunked
    assert r.status_code == 413


def test_body_cap_is_configurable():
    app, ks, _ = keys_app(MAX_BODY_BYTES="2048")
    _, secret = ks.create("admin", "P0")
    r = SyncClient(app).post(URL, content=b"x" * 3000, headers=bearer(secret))
    assert r.status_code == 413


def test_unauthenticated_bodies_are_not_read(setup):
    # A bad key with an in-limit body gets 401 and the body is never parsed (invalid JSON would be 400).
    c, _, _ = setup
    assert c.post(URL, content=b"{not json", headers=bearer("lls_" + "C" * 43)).status_code == 401


def test_test_resolver_exists_only_behind_test_mode():
    with pytest.raises(ConfigError, match="AUTH_MODE=test"):
        load_settings({"DEPLOYMENT_ID": "p", "ENGINE_HOST": "static", "ENGINE_URL": "https://x.invalid", "AUTH_MODE": "test"})
    # Even a hand-built Settings without test mode cannot reach the resolver.
    s = make_settings()
    object.__setattr__(s, "test_mode", False)
    with pytest.raises(ConfigError):
        create_app(s)


def test_default_auth_mode_is_keys_and_file_store_is_created(tmp_path):
    s = load_settings(
        {"LLS_TEST_MODE": "1", "DEPLOYMENT_ID": "d", "ENGINE_HOST": "mock", "DATA_DIR": str(tmp_path / "d")}
    )
    assert s.auth_mode == "keys"
    app = create_app(s)
    assert (tmp_path / "d" / "lls.db").exists()
    _, secret = app.state.keys.create("a", "P0")
    assert SyncClient(app).get("/v1/models", headers=bearer(secret)).status_code == 200
