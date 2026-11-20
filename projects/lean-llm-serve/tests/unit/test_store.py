import os
import sqlite3
import stat

import pytest

from lean_llm_serve.store import Store
from lean_llm_serve.store.db import MIGRATIONS


def test_file_store_is_0600_wal_and_secure_delete(tmp_path):
    path = tmp_path / "data" / "lls.db"
    s = Store.open(path)
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert s.conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert s.conn.execute("PRAGMA secure_delete").fetchone()[0] == 1
    s.conn.execute("INSERT INTO audit (ts, actor, action, detail) VALUES (1, 'x', 'y', 'z')")  # creates -wal
    for suffix in ("-wal", "-shm"):
        side = tmp_path / "data" / f"lls.db{suffix}"
        if side.exists():
            assert stat.S_IMODE(side.stat().st_mode) == 0o600


def test_existing_file_is_tightened_to_0600(tmp_path):
    path = tmp_path / "lls.db"
    Store.open(path).close()
    os.chmod(path, 0o644)
    Store.open(path).close()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600


def test_migrations_apply_once_and_set_user_version(tmp_path):
    path = tmp_path / "lls.db"
    Store.open(path).close()
    s = Store.open(path)  # second open is a no-op
    assert s.conn.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS)
    tables = {r[0] for r in s.conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
    assert {"keys", "usage_daily", "audit"} <= tables


def test_database_from_a_newer_program_is_refused(tmp_path):
    path = tmp_path / "lls.db"
    Store.open(path).close()
    raw = sqlite3.connect(path)
    raw.execute(f"PRAGMA user_version = {len(MIGRATIONS) + 1}")
    raw.close()
    with pytest.raises(RuntimeError, match="newer"):
        Store.open(path)


def test_tier_check_constraint():
    s = Store.open(":memory:")
    with pytest.raises(sqlite3.IntegrityError):
        s.conn.execute(
            "INSERT INTO keys (id, name, tier, key_hash, prefix, created_at) VALUES ('a', 'a', 'P9', 'h', 'p', 1)"
        )


def test_migration_2_adds_wakes_awake_daily_and_gpu_s():
    s = Store.open(":memory:")
    assert s.conn.execute("PRAGMA user_version").fetchone()[0] == len(MIGRATIONS)
    cols = {r["name"] for r in s.conn.execute("PRAGMA table_info(wakes)")}
    assert {"key_id", "tier", "cause", "ready_at", "ended_at", "end_reason"} <= cols
    assert {r["name"] for r in s.conn.execute("PRAGMA table_info(awake_daily)")} == {"day", "p0_s", "p1_only_s"}
    assert "gpu_s" in {r["name"] for r in s.conn.execute("PRAGMA table_info(usage_daily)")}
