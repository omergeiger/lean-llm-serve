import json

import pytest

from lean_llm_serve.auth import KeyManagementError, KeyStore, hash_key, resolve_test_identity
from lean_llm_serve.clock import FakeClock
from lean_llm_serve.errors import ApiError
from lean_llm_serve.store import Store


def make(max_invited=10, clock=None, store=None):
    clock = clock or FakeClock()
    return KeyStore(store or Store.open(":memory:"), clock, max_invited=max_invited), clock


def auth(secret):
    return f"Bearer {secret}"


def test_created_key_resolves_to_its_tier_and_quotas():
    ks, _ = make()
    key_id, secret = ks.create("alice", "P1", req_per_min=5, tokens_per_day=999)
    assert secret.startswith("lls_") and len(secret) == 47
    ident = ks.resolve(auth(secret))
    assert (ident.key_id, ident.name, ident.tier, ident.req_per_min, ident.tokens_per_day) == (key_id, "alice", "P1", 5, 999)
    assert ks.resolve(auth(ks.create("root", "P0")[1])).tier == "P0"


def test_only_the_hash_and_prefix_are_stored_never_the_secret(tmp_path):
    store = Store.open(tmp_path / "lls.db")
    ks, _ = make(store=store)
    _, secret = ks.create("alice", "P1")
    row = store.conn.execute("SELECT key_hash, prefix FROM keys").fetchone()
    assert row["key_hash"] == hash_key(secret) and row["prefix"] == secret[:8]
    store.close()
    for f in tmp_path.iterdir():  # db, wal: the secret appears in none of them
        assert secret.encode() not in f.read_bytes()


@pytest.mark.parametrize("header", [None, "", "Bearer", "Bearer ", "Basic abc", "lls_x", "Bearer lls_short", "Bearer nope"])
def test_bad_credentials_are_unauthenticated_and_never_echoed(header):
    ks, _ = make()
    with pytest.raises(ApiError) as e:
        ks.resolve(header)
    assert e.value.code == "unauthenticated"
    assert "lls_short" not in json.dumps(e.value.body())


def test_well_formed_but_unknown_key_is_refused():
    ks, _ = make()
    ks.create("alice", "P1")
    other, _ = make()
    _, foreign = other.create("bob", "P1")
    with pytest.raises(ApiError) as e:
        ks.resolve(auth(foreign))
    assert e.value.code == "unauthenticated" and foreign not in e.value.message


def test_revoke_in_another_process_takes_effect_within_cache_ttl_under_60s(tmp_path):
    clock = FakeClock()
    gateway = KeyStore(Store.open(tmp_path / "lls.db"), clock)
    cli = KeyStore(Store.open(tmp_path / "lls.db"), clock)  # second connection = the `lls` process
    _, secret = cli.create("alice", "P1")
    assert gateway.resolve(auth(secret)).name == "alice"  # now cached
    cli.revoke("alice")
    assert gateway.resolve(auth(secret)).name == "alice"  # still inside the 30 s cache
    clock._now += 31
    with pytest.raises(ApiError):
        gateway.resolve(auth(secret))
    assert 31 < 60


def test_revoke_in_the_same_process_is_immediate():
    ks, _ = make()
    _, secret = ks.create("alice", "P1")
    ks.resolve(auth(secret))
    ks.revoke("alice")
    with pytest.raises(ApiError):
        ks.resolve(auth(secret))


def test_cache_expires_and_picks_up_quota_changes():
    ks, clock = make()
    _, secret = ks.create("alice", "P1")
    assert ks.resolve(auth(secret)).req_per_min is None
    ks.set_quota("alice", req_per_min=3)
    assert ks.resolve(auth(secret)).req_per_min is None
    clock._now += 31
    assert ks.resolve(auth(secret)).req_per_min == 3


def test_hundred_keys_each_resolve_to_themselves():
    ks, _ = make(max_invited=100)
    secrets_ = {f"user{i}": ks.create(f"user{i}", "P1")[1] for i in range(100)}
    assert len(ks.list()) == 100
    for name, secret in secrets_.items():
        assert ks.resolve(auth(secret)).name == name
    with pytest.raises(KeyManagementError, match="MAX_INVITED_KEYS"):
        ks.create("one-too-many", "P1")


def test_invited_key_cap_counts_active_p1_keys_only():
    ks, _ = make(max_invited=2)
    ks.create("a", "P1")
    ks.create("b", "P1")
    ks.create("admin", "P0")  # P0 is not capped
    with pytest.raises(KeyManagementError, match="MAX_INVITED_KEYS=2"):
        ks.create("c", "P1")
    ks.revoke("a")  # revoking frees a seat
    ks.create("c", "P1")


@pytest.mark.parametrize("bad", ["", "a b", "x" * 33, "é", "a/b"])
def test_name_charset(bad):
    ks, _ = make()
    with pytest.raises(KeyManagementError, match="name"):
        ks.create(bad, "P1")


def test_duplicate_name_unknown_ref_and_double_revoke_are_clear_errors():
    ks, _ = make()
    ks.create("alice", "P1")
    with pytest.raises(KeyManagementError, match="already exists"):
        ks.create("alice", "P0")
    with pytest.raises(KeyManagementError, match="no key named"):
        ks.revoke("ghost")
    ks.revoke("alice")
    with pytest.raises(KeyManagementError, match="already revoked"):
        ks.revoke("alice")


def test_list_and_export_never_contain_secrets_and_export_has_hashes():
    ks, _ = make()
    _, secret = ks.create("alice", "P1")
    assert secret not in json.dumps(ks.list())
    assert all("key_hash" not in k for k in ks.list())
    exported = ks.export()
    assert secret not in json.dumps(exported)
    assert exported[0]["key_hash"] == hash_key(secret) and exported[0]["name"] == "alice"


def test_audit_trail_records_actions_without_secrets():
    store = Store.open(":memory:")
    ks, _ = make(store=store)
    _, secret = ks.create("alice", "P1")
    ks.set_quota("alice", tokens_per_day=5)
    ks.revoke("alice")
    rows = store.conn.execute("SELECT action, detail FROM audit ORDER BY id").fetchall()
    assert [r["action"] for r in rows] == ["key_create", "key_set", "key_revoke"]
    assert secret not in " ".join(r["detail"] for r in rows)


def test_test_resolver_is_a_plain_function_gated_by_config():
    assert resolve_test_identity("Bearer p1:bob").tier == "P1"
    with pytest.raises(ApiError):
        resolve_test_identity("Bearer lls_realkey")


def test_revoke_by_name_beats_a_name_equal_to_another_keys_id():
    ks, _ = make()
    other_id, other_secret = ks.create("other", "P1")
    _, victim_secret = ks.create(other_id, "P1")  # a name that equals the first key's id
    ks.revoke(other_id)
    assert ks.resolve(auth(other_secret)).name == "other"  # the id-lookalike name was revoked, not "other"
    with pytest.raises(ApiError):
        ks.resolve(auth(victim_secret))
