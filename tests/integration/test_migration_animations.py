"""Migrasi 0017: animasi adegan, palet, dan tugas LLM `animate_scene` (keputusan #100)."""

import json

import pytest
from sqlalchemy.exc import IntegrityError

from klipin.db.migrate import upgrade
from klipin.db.session import make_engine
from tests.integration.test_migration_longer_clips import downgrade, run
from tests.integration.test_migration_script_video import SCRIPT, _jobs


@pytest.fixture
def old_db(tmp_path):
    engine = make_engine(tmp_path / "home")
    upgrade(engine, "0016")
    run(engine, SCRIPT)
    run(engine, "INSERT INTO jobs (job_type, status, script_id) VALUES ('render_script','failed',1)")
    run(engine, "UPDATE settings SET value = json_set(value, '$.write_script', 'combo') "
                "WHERE key = 'llm_models'")
    yield engine
    engine.dispose()


def _one(engine, sql):
    with engine.connect() as conn:
        return conn.exec_driver_sql(sql).scalar()


def _models(engine) -> dict:
    return json.loads(_one(engine, "SELECT value FROM settings WHERE key = 'llm_models'"))


def test_upgrade_keeps_data_and_copies_model(old_db):
    before = _jobs(old_db)
    upgrade(old_db)
    assert _jobs(old_db) == before
    assert _one(old_db, "SELECT palette FROM scripts") == "navy"
    assert _models(old_db)["animate_scene"] == "combo"


def test_checks(old_db):
    upgrade(old_db)
    run(old_db, "INSERT INTO jobs (job_type, script_id) VALUES ('animate_script', 1)")
    for bad in ("INSERT INTO jobs (job_type) VALUES ('animate_script')",
                "INSERT INTO script_animations (script_id, source, frames) VALUES (1, 'x', 10)",
                "INSERT INTO script_animations (script_id, source, frames) VALUES (1, '{}', 0)",
                "UPDATE scripts SET palette = 'ungu'"):
        with pytest.raises(IntegrityError):
            run(old_db, bad)


def test_animation_id_never_reused(old_db):
    upgrade(old_db)
    insert = "INSERT INTO script_animations (script_id, source, frames) VALUES (1, '{}', 10)"
    run(old_db, insert)
    run(old_db, "DELETE FROM script_animations")
    run(old_db, insert)
    assert _one(old_db, "SELECT id FROM script_animations") == 2


def test_downgrade(old_db):
    before = _jobs(old_db)
    upgrade(old_db)
    run(old_db, "INSERT INTO jobs (job_type, script_id) VALUES ('animate_script', 1)")
    downgrade(old_db, "0016")
    assert _jobs(old_db) == before and "animate_scene" not in _models(old_db)
