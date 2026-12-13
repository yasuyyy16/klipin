"""Migrasi 0015: tabel `scripts` dan tugas LLM `write_script` (keputusan #98)."""

import json

import pytest
from sqlalchemy.exc import IntegrityError

from klipin.db.migrate import upgrade
from klipin.db.session import make_engine
from tests.integration.test_migration_longer_clips import downgrade, run


@pytest.fixture
def old_db(tmp_path):
    engine = make_engine(tmp_path / "home")
    upgrade(engine, "0014")
    yield engine
    engine.dispose()


def _models(engine) -> dict:
    with engine.connect() as conn:
        return json.loads(conn.exec_driver_sql(
            "SELECT value FROM settings WHERE key = 'llm_models'").scalar())


def test_write_script_model_copied_from_write_captions(old_db):
    run(old_db, "UPDATE settings SET value = '{\"judge_highlight\":\"a\",\"translate_lines\":null,"
                "\"write_captions\":\"combo\"}' WHERE key = 'llm_models'")
    upgrade(old_db, "0015")
    assert _models(old_db) == {"judge_highlight": "a", "translate_lines": None,
                               "write_captions": "combo", "write_script": "combo"}
    downgrade(old_db, "0014")
    assert "write_script" not in _models(old_db)


def test_unset_model_stays_null(old_db):
    upgrade(old_db, "0015")
    assert _models(old_db)["write_script"] is None


@pytest.mark.parametrize("values", [
    "('', 'id', 60, 'idea', '[]')",
    "('Topik', 'fr', 60, 'idea', '[]')",
    "('Topik', 'id', 181, 'idea', '[]')",
    "('Topik', 'id', 60, 'done', '[]')",
    "('Topik', 'id', 60, 'review', '[]')",  # naskah tanpa adegan tidak bisa ditinjau
    "('Topik', 'id', 60, 'idea', 'bukan json')",
])
def test_checks_reject_invalid_rows(old_db, values):
    upgrade(old_db, "0015")
    with pytest.raises(IntegrityError):
        run(old_db, "INSERT INTO scripts (topic, language, target_seconds, status, scenes) "
                    f"VALUES {values}")
