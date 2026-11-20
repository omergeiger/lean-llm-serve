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
        s.nonexistent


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
