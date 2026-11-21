"""M1.5 U1: the /chat static routes, their headers, the P0-days substitution and the x-lls-tier header."""

import pytest

from conftest import P0, SyncClient, bearer, keys_app, make_settings, p1
from lean_llm_serve.app import create_app
from lean_llm_serve.config import ConfigError
from lean_llm_serve.engine.mock import MockEngine
from lean_llm_serve.ui import serve

TYPES = {
    ".html": "text/html; charset=utf-8",
    ".mjs": "text/javascript; charset=utf-8",
    ".css": "text/css; charset=utf-8",
    ".svg": "image/svg+xml",
}
UI_HEADER_NAMES = {k.lower() for k in serve.SECURITY_HEADERS}
EXPECTED_CSP = (
    "default-src 'none'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; object-src 'none'; "
    "base-uri 'none'; form-action 'none'; frame-ancestors 'none'; require-trusted-types-for 'script'; trusted-types 'none'"
)


def ui_client(**env):
    return SyncClient(create_app(make_settings(**env), engine=MockEngine()))


def paths():
    return ["/chat"] + [f"/chat/{n}" for n in serve.FILES]


def suffix(name):
    return name[name.rindex(".") :]


def test_header_constants_are_the_design_values():
    assert serve.CSP == EXPECTED_CSP
    assert serve.SECURITY_HEADERS == {
        "Content-Security-Policy": EXPECTED_CSP,
        "X-Content-Type-Options": "nosniff",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=()",
        "Referrer-Policy": "no-referrer",
        "X-Frame-Options": "DENY",
        "Cross-Origin-Opener-Policy": "same-origin",
        "Cross-Origin-Resource-Policy": "same-origin",
        "Cache-Control": "no-cache",
    }
    for bad in ("unsafe-inline", "unsafe-eval", "*"):
        assert bad not in serve.CSP


def test_file_list_is_the_fixed_tuple():
    assert serve.FILES == (
        "index.html", "app.css", "app.mjs", "api.mjs", "sse.mjs", "errors.mjs",
        "retry.mjs", "trim.mjs", "markdown.mjs", "conversation.mjs", "icon.svg",
    )  # fmt: skip


@pytest.mark.parametrize("path", paths())
def test_get_head_and_304(path):
    c = ui_client()
    name = "index.html" if path == "/chat" else path.removeprefix("/chat/")
    r = c.get(path)
    assert r.status_code == 200
    assert r.headers["content-type"] == TYPES[suffix(name)]
    for k, v in serve.SECURITY_HEADERS.items():
        assert r.headers[k] == v
    assert "set-cookie" not in r.headers
    etag = r.headers["etag"]
    assert len(etag.strip('"')) == 16
    h = c.request("HEAD", path)
    assert h.status_code == 200 and h.content == b""
    assert h.headers["content-length"] == str(len(r.content))
    assert h.headers["content-type"] == r.headers["content-type"] and h.headers["etag"] == etag
    for k, v in serve.SECURITY_HEADERS.items():
        assert h.headers[k] == v
    n = c.get(path, headers={"If-None-Match": etag})
    assert n.status_code == 304 and n.content == b""
    for k, v in serve.SECURITY_HEADERS.items():
        assert n.headers[k] == v
    assert n.headers["etag"] == etag and "set-cookie" not in n.headers
    assert c.get(path, headers={"If-None-Match": '"0000000000000000"'}).status_code == 200


@pytest.mark.parametrize(
    "path",
    [
        "/",
        "/chat/",
        "/chat/x",
        "/chat/../app.py",
        "/chat/%2e%2e/app.py",
        "/chat/app.mjs;x",
        "/CHAT",
        "/chat/app.mjs/",
        "/chat/index.html/",
    ],
)
def test_other_paths_keep_the_m1_json_404(path):
    r = ui_client().get(path)
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"
    assert not UI_HEADER_NAMES & set(r.headers)


def test_post_to_chat_gets_the_m1_json_method_error():
    r = ui_client().post("/chat", json={})
    m1 = ui_client().post("/healthz", json={})  # the same error an M1 route gives
    assert (r.status_code, r.json()) == (m1.status_code, m1.json())
    assert r.status_code == 400 and r.json()["error"]["code"] == "invalid_request"


def test_ui_disabled_removes_the_routes():
    c = ui_client(UI_ENABLED="0")
    for path in paths():
        r = c.get(path)
        assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"
    assert c.get("/healthz").status_code == 200


def tiers_file(tmp_path, p0_days):
    f = tmp_path / "tiers.toml"
    f.write_text(f"[tiers.P0]\ncontent_days = {p0_days}\nmetadata_days = 30\n[tiers.P1]\ncontent_days = 0\nmetadata_days = 30\n")
    return str(f)


def test_p0_days_substituted_and_etag_follows(tmp_path):
    a = ui_client().get("/chat")
    b = ui_client(RETENTION_TIER_FILE=tiers_file(tmp_path, 7)).get("/chat")
    assert b'data-p0-days="30"' in a.content and b"__P0_CONTENT_DAYS__" not in a.content
    assert b'data-p0-days="7"' in b.content
    assert a.headers["etag"] != b.headers["etag"]


@pytest.mark.parametrize("count", [0, 2])
def test_wrong_placeholder_count_fails_startup(count):
    def read(name):
        return (b"<html>" + b"__P0_CONTENT_DAYS__" * count + b"</html>") if name == "index.html" else b""

    with pytest.raises(ConfigError, match="exactly one __P0_CONTENT_DAYS__"):
        serve.ui_routes(30, read)


def test_missing_listed_file_fails_startup_naming_it():
    def read(name):
        if name == "trim.mjs":
            raise FileNotFoundError(name)
        return b"__P0_CONTENT_DAYS__" if name == "index.html" else b""

    with pytest.raises(ConfigError, match="trim.mjs"):
        serve.ui_routes(30, read)


def test_static_requests_leave_throttle_and_quota_state_unchanged():
    app, ks, _ = keys_app()
    c = SyncClient(app)
    _, secret = ks.create("guest", "P1")
    c.get("/v1/models", headers=bearer(secret))
    c.get("/v1/models", headers=bearer("wrong"))  # one failed auth, so the throttle has state to compare
    conn = app.state.store.conn
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name")]

    def rows():
        return [list(conn.execute(f"SELECT * FROM {t}")) for t in tables]

    before = (rows(), dict(app.state.throttle._failures), dict(app.state.throttle._blocked_until))
    for i in range(20):
        path = paths()[i % len(paths())]
        assert c.get(path).status_code == 200 and c.request("HEAD", path).status_code == 200
    assert (rows(), dict(app.state.throttle._failures), dict(app.state.throttle._blocked_until)) == before


def test_models_returns_the_tier_header():
    app, ks, _ = keys_app()
    c = SyncClient(app)
    _, admin = ks.create("boss", "P0")
    _, guest = ks.create("guest", "P1")
    r0, r1 = c.get("/v1/models", headers=bearer(admin)), c.get("/v1/models", headers=bearer(guest))
    assert (r0.status_code, r0.headers["x-lls-tier"]) == (200, "P0")
    assert (r1.status_code, r1.headers["x-lls-tier"]) == (200, "P1")
    assert r0.json()["data"][0]["id"] == make_settings().model_name
    assert c.get("/v1/models").status_code == 401  # errors carry no tier header
    assert "x-lls-tier" not in c.get("/v1/models").headers


def test_m1_api_responses_carry_none_of_the_ui_headers():
    c = ui_client()
    body = {"messages": [{"role": "user", "content": "hi"}]}
    responses = [
        c.get("/v1/models", headers=P0),
        c.get("/healthz"),
        c.get("/readyz"),
        c.post("/v1/chat/completions", json=body, headers=p1()),
        c.get("/nope"),
    ]
    assert [r.status_code for r in responses] == [200, 200, 200, 200, 404]
    for r in responses:
        assert not UI_HEADER_NAMES & set(r.headers)


@pytest.mark.parametrize("path", paths())
def test_every_served_file_is_non_empty(path):
    r = ui_client().get(path)
    assert r.status_code == 200 and len(r.content) > 0


def test_served_page_links_only_to_served_files_and_the_icon_is_svg():
    import re

    c = ui_client()
    html = c.get("/chat").text
    refs = re.findall(r'(?:href|src)="(/chat/[^"]+)"', html)
    assert "/chat/app.mjs" in refs and "/chat/app.css" in refs
    for ref in refs:
        assert c.get(ref).status_code == 200, ref
    assert c.get("/chat/icon.svg").text.lstrip().startswith("<svg")


def test_module_imports_resolve_to_served_files():
    import re

    c = ui_client()
    for name in serve.FILES:
        if name.endswith(".mjs"):
            for target in re.findall(r"from '\./([a-z]+\.mjs)'", c.get(f"/chat/{name}").text):
                assert target in serve.FILES, f"{name} imports {target}"
