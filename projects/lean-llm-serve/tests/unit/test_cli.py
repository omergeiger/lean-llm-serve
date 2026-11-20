import io
import json

import pytest

from conftest import BASE_ENV
from lean_llm_serve import cli
from lean_llm_serve.auth import KeyStore, hash_key
from lean_llm_serve.clock import FakeClock
from lean_llm_serve.store import Store


@pytest.fixture
def env(tmp_path):
    return {**BASE_ENV, "AUTH_MODE": "keys", "DATA_DIR": str(tmp_path), "MAX_INVITED_KEYS": "2"}


def lls(env, *argv):
    out, err = io.StringIO(), io.StringIO()
    code = cli.main(list(argv), env=env, out=out, err=err)
    return code, out.getvalue(), err.getvalue()


def test_create_prints_the_secret_once_on_stdout_only(env):
    code, out, err = lls(env, "keys", "create", "alice", "--tier", "P1")
    assert code == 0
    secret = out.strip()
    assert secret.startswith("lls_") and secret not in err
    assert "shown once" in err
    _, listing, _ = lls(env, "keys", "list")
    assert "alice" in listing and secret not in listing and secret[:8] in listing
    _, exported, _ = lls(env, "keys", "export")
    assert secret not in exported and hash_key(secret) in exported


def test_created_key_authenticates_against_the_same_file(env, tmp_path):
    _, out, _ = lls(env, "keys", "create", "alice", "--tier", "P1", "--req-per-min", "7")
    ks = KeyStore(Store.open(tmp_path / "lls.db"), FakeClock())
    ident = ks.resolve("Bearer " + out.strip())
    assert (ident.name, ident.tier, ident.req_per_min) == ("alice", "P1", 7)


def test_set_and_revoke(env):
    lls(env, "keys", "create", "alice", "--tier", "P1")
    assert lls(env, "keys", "set", "alice", "--tokens-per-day", "500")[0] == 0
    assert "500" in lls(env, "keys", "list")[1]
    assert lls(env, "keys", "revoke", "alice")[0] == 0
    assert lls(env, "keys", "list")[1].count("alice") == 1  # still listed, now with a revoked date
    code, _, err = lls(env, "keys", "revoke", "alice")
    assert code == 1 and "already revoked" in err


def test_invited_cap_is_refused_with_a_clear_message(env):
    lls(env, "keys", "create", "a", "--tier", "P1")
    lls(env, "keys", "create", "b", "--tier", "P1")
    code, out, err = lls(env, "keys", "create", "c", "--tier", "P1")
    assert code == 1 and out == "" and "MAX_INVITED_KEYS=2" in err


def test_set_without_changes_and_unknown_key_are_errors(env):
    lls(env, "keys", "create", "a", "--tier", "P0")
    assert lls(env, "keys", "set", "a")[0] == 1
    assert lls(env, "keys", "revoke", "nobody")[0] == 1


def test_bad_config_exits_2_without_echoing_values(env):
    code, _, err = lls({**env, "MAX_INVITED_KEYS": "999"}, "keys", "list")
    assert code == 2 and "MAX_INVITED_KEYS" in err and "999" not in err


def test_export_is_valid_json(env):
    lls(env, "keys", "create", "a", "--tier", "P0")
    data = json.loads(lls(env, "keys", "export")[1])
    assert data[0]["name"] == "a" and "key_hash" in data[0]
