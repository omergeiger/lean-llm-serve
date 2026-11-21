"""Environment configuration: one frozen Settings, every bad variable reported at once.

The service reads only `os.environ`; it never parses a .env file (the file is for
the operator's shell, compose or systemd). Values of invalid variables are never
echoed in errors. Variables used by later build steps are parsed and validated
now so `.env.example` is complete from the start.
"""

from __future__ import annotations

import os
import re
import tomllib
from collections.abc import Callable, Iterator, Mapping
from types import MappingProxyType
from typing import Any
from urllib.parse import urlsplit

TEST_MODE_VAR = "LLS_TEST_MODE"
KNOWN_LLS_VARS = frozenset({TEST_MODE_VAR})
LOOPBACK_HOSTS = frozenset({"127.0.0.1", "::1", "localhost"})
DEPLOYMENT_ID_RE = re.compile(r"[a-z0-9-]{1,32}")  # S22: used in pod names and email headers


class ConfigError(Exception):
    def __init__(self, errors: list[str]) -> None:
        super().__init__("invalid configuration:\n  " + "\n  ".join(errors))
        self.errors = errors


# ---- parsers: str -> value, raise ValueError(message) -------------------------------------

Parser = Callable[[str], Any]


def p_str(s: str) -> str:
    return s


def p_int(lo: int | None = None, hi: int | None = None) -> Parser:
    def parse(s: str) -> int:
        try:
            v = int(s)
        except ValueError:
            raise ValueError("must be an integer") from None
        if (lo is not None and v < lo) or (hi is not None and v > hi):
            raise ValueError(f"must be an integer in [{lo}, {hi if hi is not None else 'inf'}]")
        return v

    return parse


def p_float(lo: float | None = None, hi: float | None = None) -> Parser:
    def parse(s: str) -> float:
        try:
            v = float(s)
        except ValueError:
            raise ValueError("must be a number") from None
        if v != v or (lo is not None and v < lo) or (hi is not None and v > hi):
            raise ValueError(f"must be a number in [{lo}, {hi if hi is not None else 'inf'}]")
        return v

    return parse


def p_bool(s: str) -> bool:
    if s not in ("0", "1"):
        raise ValueError("must be 0 or 1")
    return s == "1"


def p_enum(*choices: str) -> Parser:
    def parse(s: str) -> str:
        if s not in choices:
            raise ValueError("must be one of: " + ", ".join(choices))
        return s

    return parse


def p_csv(item: Parser = p_str) -> Parser:
    def parse(s: str) -> tuple:
        return tuple(item(part.strip()) for part in s.split(",") if part.strip())

    return parse


def p_deployment_id(s: str) -> str:
    if not DEPLOYMENT_ID_RE.fullmatch(s):
        raise ValueError("must match [a-z0-9-]{1,32}")
    return s


_ADDRESS_RE = re.compile(r"[^\s<>,;\"()\\\x00-\x1f\x7f-\U0010ffff@]+@[^\s<>,;\"()\\\x00-\x1f\x7f-\U0010ffff@]+")


def p_address_list(s: str) -> tuple[str, ...]:
    if "\r" in s or "\n" in s:
        raise ValueError("must not contain CR or LF")
    addrs = p_csv()(s)
    if not all(_ADDRESS_RE.fullmatch(a) for a in addrs):  # plain addr@host only: no display names, no control chars
        raise ValueError("must be comma-separated plain addresses like name@example.com")
    return addrs


# ---- the variable table: name, default (None = required), parser ----------------------------

_SPEC: list[tuple[str, str | None, Parser]] = [
    # Service
    ("DEPLOYMENT_ID", None, p_deployment_id),
    ("LISTEN_HOST", "127.0.0.1", p_str),
    ("LISTEN_PORT", "8000", p_int(1, 65535)),
    ("MAX_BODY_BYTES", "1048576", p_int(1024)),
    ("UI_ENABLED", "1", p_bool),  # M1.5: serve the web chat page under /chat (ADR-0008)
    ("REQUEST_TIMEOUT_S", "120", p_int(1)),
    ("LOG_LEVEL", "info", p_enum("debug", "info", "warning", "error")),
    # Auth
    ("AUTH_MODE", "keys", p_enum("keys", "test")),
    ("MAX_INVITED_KEYS", "10", p_int(1, 100)),  # FR-12: active P1 keys, at most 100
    # Limits (FR-7, FR-21; enforced from step 3)
    ("P0_MAX_INPUT_TOKENS", "6144", p_int(1)),
    ("P0_MAX_OUTPUT_TOKENS", "2048", p_int(1)),
    ("P1_MAX_INPUT_TOKENS", "6144", p_int(1)),
    ("P1_MAX_OUTPUT_TOKENS", "1024", p_int(1)),
    ("P1_REQUESTS_PER_MIN", "10", p_int(1)),
    ("P1_TOKENS_PER_DAY", "100000", p_int(1)),
    ("P1_WAKES_PER_KEY_PER_DAY", "2", p_int(0)),
    ("P1_AWAKE_ALLOWANCE_MIN_PER_DAY", "120", p_int(0)),
    # Scheduler (ADR-0002; GPU profile A)
    ("ENGINE_SLOTS", "4", p_int(2, 64)),
    ("P1_MAX_SLOTS", "3", p_int(1, 63)),
    ("P0_MAX_DEPTH", "20", p_int(0)),
    ("P0_MAX_WAIT_S", "300", p_int(1)),
    ("P1_MAX_DEPTH", "10", p_int(0)),
    ("P1_MAX_WAIT_S", "120", p_int(1)),
    ("AVG_GEN_S_DEFAULT", "15", p_int(1)),
    ("WARMUP_RETRY_AFTER_S_DEFAULT", "180", p_int(1)),
    # Engine and model
    ("MODEL_NAME", "qwen3-30b-a3b-instruct-2507", p_str),
    ("MODEL_CONTEXT_TOKENS", "8192", p_int(256)),  # per-slot context (ctx-size / parallel); shown by /v1/models (FR-6)
    ("MODEL_HF_REPO", "", p_str),
    ("MODEL_FILE", "", p_str),
    ("MODEL_SHA256", "", p_str),
    ("MODEL_CACHE_DIR", "~/.cache/lean-llm-serve/models/", p_str),  # D7: never inside the repo
    ("ENGINE_IMAGE", "", p_str),
    ("ENGINE_URL", "", p_str),
    ("ENGINE_API_KEY_FILE", "", p_str),  # file secret: llama-server key for ENGINE_HOST=static only
    ("MOCK_TOKENS_PER_S", "0", p_float(0)),
    ("MOCK_FIRST_TOKEN_DELAY_S", "0", p_float(0)),
    # Engine host
    ("ENGINE_HOST", "runpod", p_enum("runpod", "static", "mock")),
    ("ENGINE_GPU_TYPES", "A5000,3090,A40,L4", p_csv()),
    ("ENGINE_MAX_USD_H", "0.59", p_float(0)),
    ("IDLE_MINUTES", "15", p_int(1)),
    ("HOST_MAX_UPTIME_H", "8", p_int(1)),
    ("WAKE_TIMEOUT_S", "480", p_int(1)),
    ("WAKE_MAX_ATTEMPTS", "3", p_int(1, 10)),
    ("RUNPOD_API_KEY_FILE", "", p_str),
    ("RUNPOD_NETWORK_VOLUME_ID", "", p_str),
    # Cost
    ("BUDGET_MONTHLY_USD", "20", p_float(0)),
    ("COST_FIXED_MONTHLY_USD", "1.75", p_float(0)),
    ("BUDGET_WARN_PCT", "70", p_int(1, 100)),
    ("BUDGET_P1_CUTOFF_PCT", "85", p_int(1, 100)),
    ("BUDGET_CAP_PCT", "100", p_int(1, 100)),
    # Alerts
    ("ALERT_EMAIL_TO", "", p_address_list),
    ("ALERT_EMAIL_FROM", "", p_address_list),
    ("ALERT_SENDER", "smtp", p_enum("smtp", "mock")),
    ("SMTP_HOST", "", p_str),
    ("SMTP_PORT", "587", p_int(1, 65535)),
    ("SMTP_SECURITY", "starttls", p_enum("starttls", "ssl")),
    ("SMTP_USER", "", p_str),
    ("SMTP_PASSWORD_FILE", "", p_str),
    ("SMTP_TIMEOUT_S", "20", p_int(1)),
    ("ALERT_RETRY_DELAYS_S", "60,300,1800", p_csv(p_int(1))),
    # TLS
    ("TLS_MODE", "ip-acme", p_enum("ip-acme", "hostname-acme", "selfsigned", "off")),
    ("TLS_HOSTNAME", "", p_str),
    ("TLS_CERT_FILE", "", p_str),
    ("TLS_KEY_FILE", "", p_str),
    # Data
    ("DATA_DIR", "/var/lib/lean-llm-serve", p_str),
    ("RETENTION_TIER_FILE", "", p_str),
]

CONFIG_KEYS = tuple(name for name, _, _ in _SPEC) + (TEST_MODE_VAR,)


class Settings:
    """Frozen settings; attribute names are the lower-cased variable names."""

    __slots__ = ("_values", "warnings", "test_mode")

    def __init__(self, values: Mapping[str, Any], warnings: list[str], test_mode: bool) -> None:
        object.__setattr__(self, "_values", MappingProxyType(dict(values)))
        object.__setattr__(self, "warnings", tuple(warnings))
        object.__setattr__(self, "test_mode", test_mode)

    def __getattr__(self, name: str) -> Any:
        try:
            return self._values[name.upper()]
        except KeyError:
            raise AttributeError(name) from None

    def __setattr__(self, name: str, value: Any) -> None:
        raise AttributeError("Settings is frozen")

    def __iter__(self) -> Iterator[str]:
        return iter(self._values)


def read_secret_file(path: str, var: str) -> str:
    """Read a file secret (RUNPOD_API_KEY_FILE, ENGINE_API_KEY_FILE). The value is never echoed in errors.

    Refused if empty, unreadable, or readable by group/other (same rule as the SMTP password file, S22).
    """
    try:
        st = os.stat(os.path.expanduser(path))
        if st.st_mode & 0o077:
            raise ConfigError([f"{var}: file must not be readable by group or other (chmod 600)"])
        with open(os.path.expanduser(path), encoding="utf-8") as fh:
            value = fh.read().strip()
    except OSError:
        raise ConfigError([f"{var}: cannot read the file"]) from None
    if not value:
        raise ConfigError([f"{var}: file is empty"])
    return value


def load_settings(env: Mapping[str, str]) -> Settings:
    """Build Settings from an environment mapping or raise ConfigError listing every problem."""
    errors: list[str] = []
    warnings: list[str] = []
    values: dict[str, Any] = {}

    # Only the exact string "1" enables test mode.
    test_mode = env.get(TEST_MODE_VAR) == "1"
    for name in sorted(env):
        if name.startswith("LLS_") and name not in KNOWN_LLS_VARS:
            warnings.append(f"unknown variable {name} ignored")

    for name, default, parse in _SPEC:
        raw = env.get(name)
        if raw is None or raw == "":
            if default is None:
                errors.append(f"{name}: required")
                continue
            raw = default
        try:
            values[name] = parse(raw)
        except ValueError as exc:
            errors.append(f"{name}: {exc}")

    # Test-only modes are refused outside test mode (S19, AD-4).
    if not test_mode:
        for name, test_value in (("ENGINE_HOST", "mock"), ("ALERT_SENDER", "mock"), ("AUTH_MODE", "test")):
            if values.get(name) == test_value:
                errors.append(f"{name}={test_value} is only allowed when {TEST_MODE_VAR}=1")

    # Plaintext HTTP carries API keys: only for tests or a loopback-only listener.
    if values.get("TLS_MODE") == "off" and not test_mode and values.get("LISTEN_HOST") not in LOOPBACK_HOSTS:
        errors.append(f"TLS_MODE=off is only allowed when {TEST_MODE_VAR}=1 or LISTEN_HOST is a loopback address")

    # The test resolver accepts `Bearer p0:<anything>`: never on a non-loopback listener.
    if values.get("AUTH_MODE") == "test" and values.get("LISTEN_HOST") not in LOOPBACK_HOSTS:
        errors.append("AUTH_MODE=test is only allowed with a loopback LISTEN_HOST")

    if not errors:
        _cross_check(values, errors, warnings)
        values["RETENTION"] = load_retention(values["RETENTION_TIER_FILE"], errors)
    if errors:
        raise ConfigError(errors)
    return Settings(values, warnings, test_mode)


def _cross_check(v: dict[str, Any], errors: list[str], warnings: list[str]) -> None:
    for tier in ("P0", "P1"):
        if v[f"{tier}_MAX_INPUT_TOKENS"] + v[f"{tier}_MAX_OUTPUT_TOKENS"] > v["MODEL_CONTEXT_TOKENS"]:
            errors.append(f"{tier}_MAX_INPUT_TOKENS + {tier}_MAX_OUTPUT_TOKENS: must not exceed MODEL_CONTEXT_TOKENS")
    if v["P1_MAX_SLOTS"] >= v["ENGINE_SLOTS"]:
        errors.append("P1_MAX_SLOTS: must be below ENGINE_SLOTS so one slot stays reserved for P0")
    if not v["BUDGET_WARN_PCT"] < v["BUDGET_P1_CUTOFF_PCT"] < v["BUDGET_CAP_PCT"]:
        errors.append("BUDGET_*_PCT: need BUDGET_WARN_PCT < BUDGET_P1_CUTOFF_PCT < BUDGET_CAP_PCT")
    if v["ENGINE_HOST"] == "static" and not v["ENGINE_URL"]:
        errors.append("ENGINE_URL: required when ENGINE_HOST=static")
    if v["ENGINE_HOST"] == "static" and v["ENGINE_API_KEY_FILE"] and v["ENGINE_URL"].startswith("http://"):
        host = urlsplit(v["ENGINE_URL"]).hostname or ""
        if host not in LOOPBACK_HOSTS:
            warnings.append(
                "ENGINE_URL is plain http to a non-loopback host: the engine key travels unencrypted "
                "(acceptable only on a private network)"
            )
    if len(v["ALERT_EMAIL_FROM"]) > 1:
        errors.append("ALERT_EMAIL_FROM: must be one address")
    if v["ALERT_EMAIL_TO"] and not (v["SMTP_HOST"] and v["ALERT_EMAIL_FROM"]):
        warnings.append("ALERT_EMAIL_TO is set but SMTP_HOST or ALERT_EMAIL_FROM is missing: alerts misconfigured")


DEFAULT_RETENTION: Mapping[str, tuple[int, int]] = MappingProxyType({"P0": (30, 30), "P1": (0, 30)})


def load_retention(path: str, errors: list[str]) -> Mapping[str, tuple[int, int]]:
    """Tier -> (content_days, metadata_days) (FR-24, S7). Fails closed: every problem is a startup error that
    names the field, never the file contents. P1 content_days is fixed at 0 (AD-32)."""
    if not path:
        return DEFAULT_RETENTION
    try:
        with open(os.path.expanduser(path), "rb") as fh:
            data = tomllib.load(fh)
    except OSError:
        errors.append("RETENTION_TIER_FILE: cannot read the file")
        return DEFAULT_RETENTION
    except (tomllib.TOMLDecodeError, UnicodeDecodeError):
        errors.append("RETENTION_TIER_FILE: invalid TOML")
        return DEFAULT_RETENTION
    tiers = data.get("tiers")
    if not isinstance(tiers, dict):
        errors.append("RETENTION_TIER_FILE: [tiers] table is required")
        return DEFAULT_RETENTION
    for extra in sorted(set(tiers) - {"P0", "P1"}):
        errors.append(f"RETENTION_TIER_FILE: unknown tier {extra[:16]!r} (only P0 and P1)")
    out: dict[str, tuple[int, int]] = {}
    for tier in ("P0", "P1"):
        row = tiers.get(tier)
        if not isinstance(row, dict):
            errors.append(f"RETENTION_TIER_FILE: tiers.{tier} is required")
            continue
        vals: dict[str, int] = {}
        for field, lo in (("content_days", 0), ("metadata_days", 1)):
            v = row.get(field)
            if v is None:
                errors.append(f"RETENTION_TIER_FILE: tiers.{tier}.{field} is required")
            elif isinstance(v, bool) or not isinstance(v, int):
                errors.append(f"RETENTION_TIER_FILE: tiers.{tier}.{field} must be an integer")
            elif not lo <= v <= 90:
                errors.append(f"RETENTION_TIER_FILE: tiers.{tier}.{field} must be in [{lo}, 90]")
            else:
                vals[field] = v
        if tier == "P1" and vals.get("content_days", 0) != 0:
            errors.append("RETENTION_TIER_FILE: tiers.P1.content_days must be 0 (P1 content is never stored)")
        if len(vals) == 2:
            out[tier] = (vals["content_days"], vals["metadata_days"])
    return MappingProxyType(out) if len(out) == 2 else DEFAULT_RETENTION
