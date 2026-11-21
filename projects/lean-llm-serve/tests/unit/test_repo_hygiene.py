"""FR-30 (no weights in the repo, model cache outside it) and NFR-13 (no secrets or .env files in the tree).

Patterns are built from split pieces at runtime so this file never matches itself (D6).
"""

import re
from pathlib import Path

from lean_llm_serve.config import _SPEC

ROOT = Path(__file__).resolve().parents[2]
SKIP_DIRS = {".venv", ".git", "__pycache__", ".pytest_cache", ".ruff_cache"}
MAX_BYTES = 5 * 1024 * 1024
WEIGHT_SUFFIXES = (".gguf", ".safetensors")

# Same alternatives as the second grep in quality-gate item 3, each split so no literal token prefix appears here.
TOKEN_RE = re.compile(
    "|".join(
        [
            "sk-" + "ant-[A-Za-z0-9_-]{10,}",
            "sk" + "-[A-Za-z0-9_-]{20,}",
            "gh" + "p_[A-Za-z0-9]{20,}",
            "github" + "_pat_[A-Za-z0-9_]{20,}",
            "h" + "f_[A-Za-z0-9]{20,}",
            "AK" + "IA[0-9A-Z]{16}",
            "AI" + "za[0-9A-Za-z_-]{30,}",
            "xo" + "x[baprs]-[A-Za-z0-9-]{10,}",
        ]
    )
)


def walk(root: Path):
    for p in root.rglob("*"):
        if p.is_file() and not (SKIP_DIRS & set(p.relative_to(root).parts)):
            yield p


def weight_problems(root: Path) -> list[str]:
    bad = []
    for p in walk(root):
        size = p.stat().st_size
        if p.suffix in WEIGHT_SUFFIXES or (p.suffix == ".bin" and size > MAX_BYTES) or size > MAX_BYTES:
            bad.append(str(p.relative_to(root)))
    return bad


def env_problems(root: Path) -> list[str]:
    return [str(p.relative_to(root)) for p in walk(root) if p.name.startswith(".env") and p.name != ".env.example"]


def token_problems(root: Path) -> list[str]:
    bad = []
    for p in walk(root):
        if p.stat().st_size > MAX_BYTES:
            continue
        try:
            text = p.read_text(encoding="utf-8", errors="ignore")
        except OSError:
            continue
        if TOKEN_RE.search(text):
            bad.append(str(p.relative_to(root)))
    return bad


def test_repo_has_no_weight_files_or_large_files():
    assert weight_problems(ROOT) == []


def test_repo_has_no_env_files_except_example():
    assert (ROOT / ".env.example").is_file()
    assert env_problems(ROOT) == []


def test_repo_has_no_token_shaped_strings():
    assert token_problems(ROOT) == []


def test_model_cache_default_resolves_outside_repo():
    default = next(d for name, d, _ in _SPEC if name == "MODEL_CACHE_DIR")
    assert default
    resolved = Path(default).expanduser().resolve()
    assert not resolved.is_relative_to(ROOT.parent.parent.resolve())  # the whole git checkout, not just the project
    assert not resolved.is_relative_to(ROOT)


def test_env_example_has_model_cache_key_with_no_in_repo_value():
    lines = [ln for ln in (ROOT / ".env.example").read_text().splitlines() if ln.startswith("MODEL_CACHE_DIR=")]
    assert len(lines) == 1
    value = lines[0].split("=", 1)[1].strip()
    if value:
        assert not (ROOT / value).expanduser().resolve().is_relative_to(ROOT)
        assert not Path(value).expanduser().resolve().is_relative_to(ROOT)


def test_detectors_flag_planted_fixtures(tmp_path):
    (tmp_path / "model.gguf").write_bytes(b"x")
    (tmp_path / "big.dat").write_bytes(b"\0" * (MAX_BYTES + 1))
    (tmp_path / ".env").write_text("A=1\n")
    (tmp_path / ".env.example").write_text("A=\n")
    (tmp_path / "leak.txt").write_text("x = " + "sk" + "-" + "a1" * 12 + "\n")
    (tmp_path / "ok.txt").write_text("api_key=\n")
    (tmp_path / ".venv").mkdir()
    (tmp_path / ".venv" / "skipped.gguf").write_bytes(b"x")
    assert sorted(weight_problems(tmp_path)) == ["big.dat", "model.gguf"]
    assert env_problems(tmp_path) == [".env"]
    assert token_problems(tmp_path) == ["leak.txt"]
