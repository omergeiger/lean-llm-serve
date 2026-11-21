"""M1.5 U2: runs the Node tests of the pure UI modules (tests/ui) and cross-checks them with the server."""

import re
import shutil
import subprocess
from pathlib import Path

from lean_llm_serve.errors import ERROR_CODES

ROOT = Path(__file__).parents[2]
STATIC = ROOT / "src" / "lean_llm_serve" / "ui" / "static"


def test_node_tests_pass():
    node = shutil.which("node")
    assert node, "node is required to run the UI tests (tests/ui); install Node 22 or newer and rerun (dev-time only)"
    # A glob, not the directory: newer Node versions treat a directory argument as a module to load.
    r = subprocess.run([node, "--test", "tests/ui/*.test.mjs"], cwd=ROOT, capture_output=True, text=True, timeout=60)
    assert r.returncode == 0, "node --test failed:\n" + r.stdout[-3000:] + r.stderr[-1000:]
    assert re.search(r"^# pass [1-9]", r.stdout, re.M) or re.search(r"ℹ pass [1-9]", r.stdout), r.stdout[-500:]


def test_every_server_error_code_has_a_ui_message():
    source = (STATIC / "errors.mjs").read_text()
    ui_codes = set(re.findall(r"^  ([a-z_]+): \{ text:", source, re.M))
    assert ui_codes == set(ERROR_CODES)
