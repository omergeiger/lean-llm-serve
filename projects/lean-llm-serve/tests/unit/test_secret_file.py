import os

import pytest

from lean_llm_serve.config import ConfigError, read_secret_file


def test_reads_strips_and_refuses_open_permissions(tmp_path):
    f = tmp_path / "k"
    f.write_text("  s3cret-value\n")
    os.chmod(f, 0o600)
    assert read_secret_file(str(f), "X_FILE") == "s3cret-value"
    os.chmod(f, 0o644)
    with pytest.raises(ConfigError) as e:
        read_secret_file(str(f), "X_FILE")
    assert "s3cret" not in str(e.value)


def test_missing_and_empty_files_fail_without_echoing_the_path_contents(tmp_path):
    with pytest.raises(ConfigError):
        read_secret_file(str(tmp_path / "nope"), "X_FILE")
    f = tmp_path / "e"
    f.write_text("\n")
    os.chmod(f, 0o600)
    with pytest.raises(ConfigError, match="empty"):
        read_secret_file(str(f), "X_FILE")


def test_runpod_requires_its_settings_before_building(tmp_path):
    from conftest import make_settings
    from lean_llm_serve.app import create_app

    with pytest.raises(ConfigError) as e:
        create_app(make_settings(ENGINE_HOST="runpod", LLS_TEST_MODE="1"))
    assert "RUNPOD_API_KEY_FILE" in str(e.value) and "ENGINE_IMAGE" in str(e.value)


def test_runpod_refuses_a_tag_image_and_a_bad_model_hash_at_startup(tmp_path):
    from conftest import make_settings
    from lean_llm_serve.app import create_app

    key = tmp_path / "k"
    key.write_text("x\n")
    os.chmod(key, 0o400)
    base = dict(
        ENGINE_HOST="runpod",
        LLS_TEST_MODE="1",
        RUNPOD_API_KEY_FILE=str(key),
        RUNPOD_NETWORK_VOLUME_ID="vol1",
        MODEL_HF_REPO="owner/name",
        MODEL_FILE="m.gguf",
        MODEL_SHA256="a" * 64,
    )
    with pytest.raises(ConfigError) as e:
        create_app(make_settings(**base, ENGINE_IMAGE="ghcr.io/x/lls-engine:latest"))
    assert "ENGINE_IMAGE" in str(e.value) and "digest" in str(e.value)
    with pytest.raises(ConfigError) as e:
        create_app(make_settings(**{**base, "MODEL_SHA256": "ABC"}, ENGINE_IMAGE="ghcr.io/x/e@sha256:" + "b" * 64))
    assert "MODEL_SHA256" in str(e.value)
    with pytest.raises(ConfigError) as e:
        create_app(make_settings(**{**base, "MODEL_FILE": ""}, ENGINE_IMAGE="ghcr.io/x/e@sha256:" + "b" * 64))
    assert "MODEL_FILE" in str(e.value)
