"""M1.5 U3: static scans of the page files (design 15.5): size, allow-list, forbidden APIs, external URLs,
inline script/style, the R-S-7 fetch options, the icon and the secret-scan pattern."""

import re
from pathlib import Path

import pytest

from lean_llm_serve.ui import serve

ROOT = Path(__file__).parents[2]
STATIC = ROOT / "src" / "lean_llm_serve" / "ui" / "static"
MJS = sorted(p for p in STATIC.glob("*.mjs"))

# Forbidden in every .mjs file (comments included, so the words do not appear at all).
FORBIDDEN = {
    "innerHTML": r"\binnerHTML\b",
    "outerHTML": r"\bouterHTML\b",
    "insertAdjacentHTML": r"\binsertAdjacent(HTML|Element|Text)\b",
    "document.write": r"\bdocument\s*\.\s*write(ln)?\b",
    "eval": r"\beval\s*\(",
    "new Function": r"\bnew\s+Function\b",
    "Function(": r"(?<![\w.])Function\s*\(",
    "string timer": r"\bset(Timeout|Interval)\s*\(\s*['\"`]",
    "localStorage": r"\blocalStorage\b",
    "sessionStorage": r"\bsessionStorage\b",
    "indexedDB": r"\bindexedDB\b",
    "document.cookie": r"\bdocument\s*\.\s*cookie\b",
    "console": r"\bconsole\s*\.",
    "sendBeacon": r"\bsendBeacon\b",
    "DOMParser": r"\bDOMParser\b",
    "createContextualFragment": r"\bcreateContextualFragment\b",
    "srcdoc": r"\bsrcdoc\b",
    "dynamic import": r"\bimport\s*\(",
    "createElement script": r"createElement\s*\(\s*['\"`]\s*script",
    "setAttribute on*": r"setAttribute\s*\(\s*['\"`]\s*on",
    "setAttribute style": r"setAttribute\s*\(\s*['\"`]\s*style",
    "Worker": r"\bnew\s+(Shared)?Worker\b",
    "postMessage": r"\bpostMessage\b",
    "bracket access with a string": r"[\w)\]]\s*\[\s*['\"`]",
    "document.domain": r"\bdocument\s*\.\s*domain\b",
    "WebSocket/EventSource": r"\bnew\s+(WebSocket|EventSource)\b",
    "trustedTypes": r"\btrustedTypes\b",
}
SCHEME_URL = re.compile(r"[a-z][a-z0-9+.-]*://[^\s'\"<>)]+", re.I)
PROTOCOL_RELATIVE = re.compile(r"['\"(=]\s*//[^\s'\"<>)]+")  # in markup, CSS and string literals


def test_total_size_within_nfr_15():
    assert sum(p.stat().st_size for p in STATIC.iterdir() if p.is_file()) <= 100 * 1024


def test_allow_list_equals_directory_and_no_file_is_empty():
    assert {p.name for p in STATIC.iterdir() if p.is_file()} == set(serve.FILES)
    assert [p.name for p in STATIC.iterdir() if p.is_file() and p.stat().st_size == 0] == []


@pytest.mark.parametrize("path", MJS, ids=lambda p: p.name)
@pytest.mark.parametrize("name", sorted(FORBIDDEN))
def test_no_forbidden_api(path, name):
    m = re.search(FORBIDDEN[name], path.read_text())
    assert m is None, f"{path.name}: forbidden {name}: {m.group(0)!r}"


def test_the_scanner_itself_catches_the_forbidden_forms():
    samples = {
        "innerHTML": "el.innerHTML = x",
        "insertAdjacentHTML": "el.insertAdjacentHTML('a', x)",
        "document.write": "document.write(x)",
        "eval": "eval(x)",
        "new Function": "new Function('a')",
        "string timer": "setTimeout('x()', 1)",
        "bracket access with a string": "el['inner' + 'HTML']",
        "createElement script": 'document.createElement( "script" )',
        "setAttribute on*": "a.setAttribute('onclick', x)",
        "dynamic import": "import('./x.mjs')",
    }
    for name, text in samples.items():
        assert re.search(FORBIDDEN[name], text), name


@pytest.mark.parametrize("path", sorted(STATIC.iterdir()), ids=lambda p: p.name)
def test_no_absolute_external_url(path):
    text = path.read_text()
    if path.name == "icon.svg":
        text = text.replace('xmlns="http://www.w3.org/2000/svg"', "")  # a namespace name, not a fetch
    found = SCHEME_URL.findall(text) + PROTOCOL_RELATIVE.findall(text)
    assert found == [], f"{path.name}: external URL {found}"


def test_index_html_has_no_inline_script_or_style_and_root_relative_urls():
    html = (STATIC / "index.html").read_text()
    for m in re.finditer(r"<script\b([^>]*)>(.*?)</script>", html, re.S | re.I):
        assert "src=" in m.group(1) and m.group(2).strip() == "", "inline script body"
    assert len(re.findall(r"<script\b", html, re.I)) == 1
    assert re.search(r'<script type="module" src="/chat/app\.mjs"></script>', html)
    assert not re.search(r"<style\b", html, re.I)
    assert not re.search(r"\sstyle\s*=", html, re.I)
    assert not re.search(r"\son[a-z]+\s*=", html, re.I)
    assert not re.search(r"javascript:", html, re.I)
    for url in re.findall(r'(?:href|src|action)="([^"]*)"', html):
        assert url.startswith("/chat/"), url
    assert html.count("__P0_CONTENT_DAYS__") == 1
    assert 'data-p0-days="__P0_CONTENT_DAYS__"' in html


def test_html_attributes_the_design_requires():
    html = (STATIC / "index.html").read_text()
    assert 'autocomplete="username"' in html and 'autocomplete="current-password"' in html
    assert 'spellcheck="false"' in html and 'autocapitalize="off"' in html
    assert 'autocomplete="off"' not in html
    assert re.search(r'<textarea[^>]*dir="auto"', html)
    assert 'role="status"' in html and 'role="alert"' in html


def test_every_form_posts_so_a_key_can_never_reach_a_url():
    html = (STATIC / "index.html").read_text()
    forms = re.findall(r"<form\b[^>]*>", html)
    assert len(forms) == 2 and all('method="post"' in f for f in forms)
    assert not re.search(r"method\s*=\s*[\"']?get", html, re.I)


def test_a_stale_turn_is_guarded_by_the_per_turn_token():
    app = (STATIC / "app.mjs").read_text()
    assert re.search(r"function newChat\(\) \{\s*gate\.invalidate\(\)", app)
    assert "gate.begin()" in app and "if (!live()) return;" in app


def test_icon_svg_is_inert():
    svg = (STATIC / "icon.svg").read_text()
    assert svg.lstrip().startswith("<svg")
    assert not re.search(r"<script|<foreignObject|<use\b|<image\b|<a\b|<style\b", svg, re.I)
    assert not re.search(r"\son[a-z]+\s*=", svg, re.I)
    assert not re.search(r"href\s*=|url\(|javascript:|data:", svg, re.I)


def test_every_fetch_in_api_sets_the_four_options():
    text = (STATIC / "api.mjs").read_text()
    calls = [m.start() for m in re.finditer(r"\bfetch\s*\(", text)]
    assert calls, "api.mjs must call fetch"
    for start in calls:
        depth, i = 0, text.index("(", start)
        for j in range(i, len(text)):
            depth += {"(": 1, ")": -1}.get(text[j], 0)
            if depth == 0:
                break
        call = text[i : j + 1]
        for opt in ("redirect: 'error'", "credentials: 'omit'", "cache: 'no-store'", "referrerPolicy: 'no-referrer'"):
            assert opt in call, f"fetch call lacks {opt}"
    for path in MJS:
        if path.name != "api.mjs":
            assert not re.search(r"\bfetch\s*\(|XMLHttpRequest", path.read_text()), f"{path.name} must not use the network"


def test_links_open_safely_and_page_sets_no_cookie_or_title():
    app = (STATIC / "app.mjs").read_text()
    assert "'noopener noreferrer nofollow'" in app and "'_blank'" in app and "'no-referrer'" in app
    assert not re.search(r"document\s*\.\s*title\s*=", app)
    assert "location.search" not in app and "location.hash" not in app and "history." not in app


def test_page_reads_the_p0_days_and_drops_the_key_on_pagehide():
    app = (STATIC / "app.mjs").read_text()
    assert "dataset.p0Days" in app
    assert re.search(r"addEventListener\('pagehide',.{0,200}?api\.forget\(\)", app, re.S)
    assert "location.origin" in app


# The gate's secret-scan pattern (quality-gate item 3), built from pieces so this file does not match itself.
SECRET_RE = re.compile("(api[_-]?" + "key|sec" + "ret|tok" + "en|passw(or)?" + r"d|BEGIN [A-Z ]*PRIVATE " + r"KEY)\s*[:=]", re.I)


@pytest.mark.parametrize("path", sorted(STATIC.iterdir()), ids=lambda p: p.name)
def test_secret_scan_pattern_clean(path):
    m = SECRET_RE.search(path.read_text())
    assert m is None, f"{path.name}: {m.group(0)!r}"
