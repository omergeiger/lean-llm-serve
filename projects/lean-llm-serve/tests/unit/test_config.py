import re
from pathlib import Path

import pytest

from conftest import BASE_ENV, make_settings
from lean_llm_serve.config import CONFIG_KEYS, ConfigError, load_settings


def test_defaults_match_accepted_profile():
    s = make_settings()
    assert (s.engine_slots, s.p1_max_slots) == (4, 3)
    assert (s.p0_max_wait_s, s.p0_max_depth) == (300, 20)
    assert (s.p1_max_wait_s, s.p1_max_depth) == (120, 10)
    assert s.request_timeout_s == 120
    assert s.alert_retry_delays_s == (60, 300, 1800)
    assert s.engine_gpu_types == ("A5000", "3090", "A40", "L4")


def test_settings_are_frozen():
    s = make_settings()
    with pytest.raises(AttributeError):
        s.engine_slots = 9
    with pytest.raises(AttributeError):
        _ = s.nonexistent


def test_empty_value_means_default():
    assert make_settings(ENGINE_SLOTS="").engine_slots == 4


def test_missing_deployment_id_is_an_error():
    env = {k: v for k, v in BASE_ENV.items() if k != "DEPLOYMENT_ID"}
    with pytest.raises(ConfigError, match="DEPLOYMENT_ID: required"):
        load_settings(env)


@pytest.mark.parametrize("bad", ["Prod", "has_underscore", "a" * 33, "sp ace", "dot.id", "-é-"])
def test_deployment_id_charset_rejected(bad):
    with pytest.raises(ConfigError, match="DEPLOYMENT_ID"):
        make_settings(DEPLOYMENT_ID=bad)


@pytest.mark.parametrize("good", ["a", "prod-1", "0-9-a", "a" * 32])
def test_deployment_id_charset_accepted(good):
    assert make_settings(DEPLOYMENT_ID=good).deployment_id == good


def test_all_bad_variables_reported_together_without_echoing_values():
    with pytest.raises(ConfigError) as ei:
        make_settings(ENGINE_SLOTS="many", LISTEN_PORT="70000", TLS_MODE="weird", IDLE_MINUTES="-1")
    msg = str(ei.value)
    for name in ("ENGINE_SLOTS", "LISTEN_PORT", "TLS_MODE", "IDLE_MINUTES"):
        assert name in msg
    assert "weird" not in msg and "70000" not in msg
    assert len(ei.value.errors) == 4


@pytest.mark.parametrize("name,value", [("ENGINE_HOST", "mock"), ("ALERT_SENDER", "mock"), ("AUTH_MODE", "test")])
def test_test_only_modes_refused_without_test_mode(name, value):
    env = {"DEPLOYMENT_ID": "prod-1", name: value}
    with pytest.raises(ConfigError, match=f"{name}={value} is only allowed"):
        load_settings(env)


@pytest.mark.parametrize("flag", ["", "0", "true", "yes", "2"])
def test_only_exact_one_enables_test_mode(flag):
    env = {**BASE_ENV, "LLS_TEST_MODE": flag}
    with pytest.raises(ConfigError):
        load_settings(env)


def test_production_defaults_load_without_test_mode():
    s = load_settings({"DEPLOYMENT_ID": "prod-1"})
    assert s.test_mode is False and s.engine_host == "runpod" and s.auth_mode == "keys"


def test_p1_slots_must_leave_a_reserved_p0_slot():
    with pytest.raises(ConfigError, match="P1_MAX_SLOTS"):
        make_settings(ENGINE_SLOTS="4", P1_MAX_SLOTS="4")


def test_budget_stage_order_validated():
    with pytest.raises(ConfigError, match="BUDGET_"):
        make_settings(BUDGET_WARN_PCT="90", BUDGET_P1_CUTOFF_PCT="85")


def test_static_host_requires_engine_url():
    with pytest.raises(ConfigError, match="ENGINE_URL"):
        load_settings({"DEPLOYMENT_ID": "x", "ENGINE_HOST": "static"})


def test_alert_address_rejects_header_injection():
    with pytest.raises(ConfigError, match="ALERT_EMAIL_TO"):
        make_settings(ALERT_EMAIL_TO="a@example.com\r\nBcc: x@example.com")


def test_unknown_lls_vars_warn_and_alerts_misconfig_warns():
    s = make_settings(LLS_TYPO="1", ALERT_EMAIL_TO="admin@example.com")
    assert any("LLS_TYPO" in w for w in s.warnings)
    assert any("misconfigured" in w for w in s.warnings)


def test_env_example_lists_every_config_key_with_no_values():
    text = (Path(__file__).parents[2] / ".env.example").read_text()
    for key in CONFIG_KEYS:
        assert re.search(rf"^{key}=$", text, re.M), f"{key} missing or has a value in .env.example"


# ---- step 2 additions ----------------------------------------------------------------------


def _prod_env(**extra):
    """Production-shaped env: no LLS_TEST_MODE, no mocks."""
    return {"DEPLOYMENT_ID": "prod-1", "ENGINE_HOST": "static", "ENGINE_URL": "https://x.invalid", **extra}


def test_tls_off_refused_outside_test_mode_on_a_public_listener():
    with pytest.raises(ConfigError, match="TLS_MODE=off"):
        load_settings(_prod_env(TLS_MODE="off", LISTEN_HOST="0.0.0.0"))
    with pytest.raises(ConfigError, match="TLS_MODE=off"):  # default LISTEN_HOST is loopback, so name a public one
        load_settings(_prod_env(TLS_MODE="off", LISTEN_HOST="203.0.113.7"))


def test_tls_off_allowed_in_test_mode_or_on_loopback():
    assert load_settings(_prod_env(TLS_MODE="off")).tls_mode == "off"  # default listener is 127.0.0.1
    assert load_settings(_prod_env(TLS_MODE="off", LISTEN_HOST="::1")).tls_mode == "off"
    assert make_settings(TLS_MODE="off", LISTEN_HOST="0.0.0.0", AUTH_MODE="keys").tls_mode == "off"  # LLS_TEST_MODE=1


def test_test_auth_refused_on_non_loopback_listener():
    with pytest.raises(ConfigError, match="AUTH_MODE=test"):
        make_settings(AUTH_MODE="test", LISTEN_HOST="0.0.0.0")
    assert make_settings(AUTH_MODE="test", LISTEN_HOST="127.0.0.1").auth_mode == "test"


def test_tls_on_modes_unaffected_by_the_guard():
    assert load_settings(_prod_env(TLS_MODE="selfsigned", LISTEN_HOST="0.0.0.0")).tls_mode == "selfsigned"


def test_max_invited_keys_default_and_bounds():
    assert make_settings().max_invited_keys == 10
    assert make_settings(MAX_INVITED_KEYS="100").max_invited_keys == 100
    for bad in ("0", "101", "ten"):
        with pytest.raises(ConfigError, match="MAX_INVITED_KEYS"):
            make_settings(MAX_INVITED_KEYS=bad)


def test_token_limits_must_fit_the_context():
    with pytest.raises(ConfigError, match="P1_MAX_INPUT_TOKENS"):
        make_settings(P1_MAX_INPUT_TOKENS="8000")


def test_static_engine_key_over_plain_http_to_a_remote_host_warns():
    base = {"ENGINE_HOST": "static", "ENGINE_API_KEY_FILE": "/x/key"}
    remote = make_settings(**base, ENGINE_URL="http://10.0.0.5:8080")
    assert any("unencrypted" in w for w in remote.warnings)
    assert not any("unencrypted" in w for w in make_settings(**base, ENGINE_URL="http://127.0.0.1:8080").warnings)
    assert not any("unencrypted" in w for w in make_settings(**base, ENGINE_URL="https://e.example").warnings)


# ---- step 7: RETENTION_TIER_FILE fails closed (S7, AD-32) ------------------------------------

GOOD_TIERS = "[tiers.P0]\ncontent_days = 10\nmetadata_days = 20\n[tiers.P1]\ncontent_days = 0\nmetadata_days = 5\n"


def retention_env(tmp_path, text):
    f = tmp_path / "tiers.toml"
    f.write_bytes(text if isinstance(text, bytes) else text.encode())
    return {"RETENTION_TIER_FILE": str(f)}


def test_retention_defaults_when_no_file():
    assert dict(make_settings().retention) == {"P0": (30, 30), "P1": (0, 30)}


def test_retention_file_is_read(tmp_path):
    assert dict(make_settings(**retention_env(tmp_path, GOOD_TIERS)).retention) == {"P0": (10, 20), "P1": (0, 5)}


@pytest.mark.parametrize(
    "text,field",
    [
        ("[tiers.P0\n", "invalid TOML"),
        (b"\xff\xfe", "invalid TOML"),
        ("", "[tiers] table is required"),
        (GOOD_TIERS + "[tiers.P2]\ncontent_days = 1\nmetadata_days = 1\n", "unknown tier"),
        ("[tiers.P0]\ncontent_days = 10\nmetadata_days = 20\n", "tiers.P1 is required"),
        (
            "[tiers.P0]\nmetadata_days = 20\n[tiers.P1]\ncontent_days = 0\nmetadata_days = 5\n",
            "tiers.P0.content_days is required",
        ),
        (GOOD_TIERS.replace("metadata_days = 20", "metadata_days = 'x'"), "tiers.P0.metadata_days must be an integer"),
        (GOOD_TIERS.replace("content_days = 10", "content_days = true"), "tiers.P0.content_days must be an integer"),
        (GOOD_TIERS.replace("content_days = 10", "content_days = 1.5"), "tiers.P0.content_days must be an integer"),
        (GOOD_TIERS.replace("content_days = 10", "content_days = 91"), "tiers.P0.content_days must be in [0, 90]"),
        (GOOD_TIERS.replace("content_days = 10", "content_days = -1"), "tiers.P0.content_days must be in [0, 90]"),
        (GOOD_TIERS.replace("metadata_days = 20", "metadata_days = 0"), "tiers.P0.metadata_days must be in [1, 90]"),
        (GOOD_TIERS.replace("metadata_days = 5", "metadata_days = 91"), "tiers.P1.metadata_days must be in [1, 90]"),
        (GOOD_TIERS.replace("[tiers.P1]\ncontent_days = 0", "[tiers.P1]\ncontent_days = 1"), "tiers.P1.content_days must be 0"),
    ],
)
def test_retention_file_problems_refuse_startup_naming_the_field(tmp_path, text, field):
    with pytest.raises(ConfigError) as ei:
        make_settings(**retention_env(tmp_path, text))
    assert field in str(ei.value) and "RETENTION_TIER_FILE" in str(ei.value)


def test_retention_missing_file_refuses_startup(tmp_path):
    with pytest.raises(ConfigError, match="RETENTION_TIER_FILE: cannot read the file"):
        make_settings(RETENTION_TIER_FILE=str(tmp_path / "nope.toml"))


# ---- M1.5: UI_ENABLED ------------------------------------------------------------------------


def test_ui_enabled_defaults_on_and_zero_turns_it_off():
    assert make_settings().ui_enabled is True
    assert make_settings(UI_ENABLED="").ui_enabled is True
    assert make_settings(UI_ENABLED="1").ui_enabled is True
    assert make_settings(UI_ENABLED="0").ui_enabled is False


@pytest.mark.parametrize("bad", ["yes", "true", "2", "-1", "off"])
def test_ui_enabled_invalid_value_is_a_startup_error(bad):
    with pytest.raises(ConfigError, match="UI_ENABLED: must be 0 or 1") as ei:
        make_settings(UI_ENABLED=bad)
    assert bad not in str(ei.value)
