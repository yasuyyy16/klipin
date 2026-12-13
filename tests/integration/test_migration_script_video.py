"""Migrasi 0016: produksi video faceless (keputusan #99)."""

import json

import pytest
from sqlalchemy.exc import IntegrityError

from klipin.db.migrate import upgrade
from klipin.db.session import make_engine
from tests.integration.test_migration_longer_clips import downgrade, run

SCRIPT = ("INSERT INTO scripts (id, topic, status, scenes) "
          "VALUES (1, 'Gurita', 'approved', '[{\"narration\":\"Halo.\"}]')")


@pytest.fixture
def old_db(tmp_path):
    engine = make_engine(tmp_path / "home")
    upgrade(engine, "0015")
    run(engine, "INSERT INTO source_streams (id, platform, source_type, title, status) "
                "VALUES (1, 'local', 'local_file', 'Uji', 'ready')")
    run(engine, "INSERT INTO jobs (id, job_type, status, source_stream_id, progress_pct) "
                "VALUES (1, 'download', 'failed', 1, 40)")
    run(engine, "INSERT INTO jobs (id, job_type, source_stream_id, retry_of_job_id) "
                "VALUES (2, 'download', 1, 1)")
    run(engine, SCRIPT)
    yield engine
    engine.dispose()


def _jobs(engine) -> list[tuple]:
    with engine.connect() as conn:
        return [tuple(r) for r in conn.exec_driver_sql(
            "SELECT id, job_type, status, source_stream_id, progress_pct, retry_of_job_id "
            "FROM jobs ORDER BY id")]


def test_jobs_and_children_survive_upgrade(old_db):
    before = _jobs(old_db)
    upgrade(old_db, "0016")
    assert _jobs(old_db) == before
    with old_db.connect() as conn:
        voices = json.loads(conn.exec_driver_sql(
            "SELECT value FROM settings WHERE key = 'tts_voices'").scalar())
    assert set(voices) == {"id", "en"}


@pytest.mark.parametrize("job_type", ["voice_script", "render_script"])
def test_script_job_requires_script_id(old_db, job_type):
    upgrade(old_db, "0016")
    with pytest.raises(IntegrityError):
        run(old_db, f"INSERT INTO jobs (job_type, source_stream_id) VALUES ('{job_type}', 1)")
    run(old_db, f"INSERT INTO jobs (job_type, script_id) VALUES ('{job_type}', 1)")


def test_stream_job_still_requires_stream(old_db):
    upgrade(old_db, "0016")
    with pytest.raises(IntegrityError):
        run(old_db, "INSERT INTO jobs (job_type, script_id) VALUES ('download', 1)")


def test_only_one_active_job_per_script(old_db):
    upgrade(old_db, "0016")
    run(old_db, "INSERT INTO jobs (job_type, script_id) VALUES ('voice_script', 1)")
    with pytest.raises(IntegrityError):
        run(old_db, "INSERT INTO jobs (job_type, script_id) VALUES ('render_script', 1)")
    run(old_db, "UPDATE jobs SET status = 'failed' WHERE script_id = 1")
    run(old_db, "INSERT INTO jobs (job_type, script_id) VALUES ('render_script', 1)")


def test_deleting_script_removes_its_jobs_and_voices(old_db):
    upgrade(old_db, "0016")
    run(old_db, "INSERT INTO jobs (job_type, script_id) VALUES ('voice_script', 1)")
    run(old_db, "INSERT INTO script_voices (script_id, voice_key, duration_ms) VALUES (1, 'a', 900)")
    run(old_db, "DELETE FROM scripts WHERE id = 1")
    with old_db.connect() as conn:
        assert conn.exec_driver_sql("SELECT count(*) FROM script_voices").scalar() == 0
    assert len(_jobs(old_db)) == 2


def test_downgrade_removes_script_jobs(old_db):
    before = _jobs(old_db)
    upgrade(old_db, "0016")
    run(old_db, "INSERT INTO jobs (job_type, script_id) VALUES ('voice_script', 1)")
    downgrade(old_db, "0015")
    assert _jobs(old_db) == before
    with old_db.connect() as conn:
        assert conn.exec_driver_sql("SELECT topic FROM scripts").scalar() == "Gurita"
