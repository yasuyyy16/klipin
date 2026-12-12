"""Migrasi 0014: beberapa Akun Unggah per platform, satu bawaan (keputusan #96)."""

import pytest
from sqlalchemy.exc import IntegrityError

from klipin.db.migrate import upgrade
from klipin.db.session import make_engine
from tests.integration.test_migration_longer_clips import downgrade, run


def _account(engine, acc_id: int, platform: str, status: str = "connected", default: bool | None = None):
    col, val = ("", "") if default is None else (", is_default", f", {int(default)}")
    run(engine, "INSERT INTO upload_accounts (id, platform, external_account_id, display_name, keyring_ref, "
                f"scopes, account_status{col}) VALUES ({acc_id}, '{platform}', 'e{acc_id}', 'n', 'r{acc_id}', "
                f"'s', '{status}'{val})")


def _rows(engine, cols: str) -> list[tuple]:
    with engine.connect() as conn:
        return [tuple(r) for r in conn.exec_driver_sql(f"SELECT {cols} FROM upload_accounts ORDER BY id")]


@pytest.fixture
def old_db(tmp_path):
    engine = make_engine(tmp_path / "home")
    upgrade(engine, "0013")
    yield engine
    engine.dispose()


def test_existing_account_becomes_default(old_db):
    _account(old_db, 1, "youtube", "disconnected")
    _account(old_db, 2, "youtube", "needs_reauth")
    _account(old_db, 3, "youtube")
    _account(old_db, 4, "tiktok", "needs_reauth")
    upgrade(old_db)
    assert _rows(old_db, "id, is_default") == [(1, 0), (2, 0), (3, 1), (4, 1)]


def test_many_connected_but_one_default_per_platform(old_db):
    upgrade(old_db)
    _account(old_db, 1, "youtube", default=True)
    _account(old_db, 2, "youtube", default=False)
    _account(old_db, 3, "tiktok", default=True)
    with pytest.raises(IntegrityError):
        _account(old_db, 4, "youtube", default=True)


def test_downgrade_keeps_default_connected(old_db):
    upgrade(old_db)
    _account(old_db, 1, "youtube", default=False)
    _account(old_db, 2, "youtube", default=True)
    _account(old_db, 3, "youtube", default=False)
    downgrade(old_db, "0013")
    assert _rows(old_db, "id, account_status") == [(1, "disconnected"), (2, "connected"), (3, "disconnected")]
