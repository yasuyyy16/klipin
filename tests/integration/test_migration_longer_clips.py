"""Migrasi 0007: melonggarkan CHECK tanpa kehilangan satu baris pun (keputusan #71)."""

import pytest
from alembic import command
from sqlalchemy.exc import IntegrityError

from klipin.db.migrate import alembic_config, upgrade
from klipin.db.session import make_engine

TABLES = ("clips", "clip_layers", "jobs", "cam_regions", "uploads", "media_assets")


def downgrade(engine, revision: str) -> None:
    cfg = alembic_config()
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.downgrade(cfg, revision)


def snapshot(engine) -> dict:
    with engine.connect() as conn:
        return {t: conn.exec_driver_sql(f"SELECT * FROM {t} ORDER BY id").fetchall()
                for t in TABLES}


def run(engine, sql: str) -> None:
    with engine.begin() as conn:
        conn.exec_driver_sql(sql)


def insert_clip(engine, clip_id, status, start, end, cut=0):
    run(engine, "INSERT INTO clips (id, source_stream_id, origin, status, start_ms, end_ms, "
                "cut_ms, layout_preset_id, subtitle_style_id) VALUES "
                f"({clip_id}, 1, 'auto', '{status}', {start}, {end}, {cut}, 1, 1)")


@pytest.fixture
def old_db(tmp_path):
    """Database di versi 0006 (aturan 90 detik) dengan Klip beserta baris anaknya."""
    engine = make_engine(tmp_path / "home")
    upgrade(engine, "0006")
    run(engine, "INSERT INTO channels (id, platform, name) VALUES (1, 'youtube', 'Kanal')")
    run(engine, "INSERT INTO source_streams (id, channel_id, source_type, platform, source_url, "
                "title) VALUES (1, 1, 'vod_url', 'youtube', 'https://youtu.be/x', 'Stream')")
    insert_clip(engine, 1, "approved", 0, 60_000)
    run(engine, "INSERT INTO media_assets (id, kind, name, ext, size_bytes) "
                "VALUES (1, 'image', 'a.png', 'png', 10)")
    run(engine, "INSERT INTO clip_layers (clip_id, asset_id, role, sort_order, duration_ms) "
                "VALUES (1, 1, 'overlay', 0, 3000)")
    run(engine, "INSERT INTO jobs (job_type, source_stream_id, clip_id) VALUES ('render', 1, 1)")
    run(engine, "INSERT INTO cam_regions (clip_id, role, x, y, w, h) "
                "VALUES (1, 'cam', 0.1, 0.1, 0.2, 0.2)")
    run(engine, "INSERT INTO uploads (clip_id, platform) VALUES (1, 'tiktok')")
    yield engine
    engine.dispose()


def test_upgrade_keeps_every_row_and_relaxes_limits(old_db):
    with pytest.raises(IntegrityError):
        insert_clip(old_db, 2, "approved", 0, 120_000)
    before = snapshot(old_db)
    assert all(before[t] for t in TABLES)

    upgrade(old_db, "0012")  # 0013 menambah kolom, jadi baris dibandingkan sebelum itu

    assert snapshot(old_db) == before
    upgrade(old_db)
    with old_db.connect() as conn:
        assert conn.exec_driver_sql("PRAGMA integrity_check").scalar() == "ok"
        assert conn.exec_driver_sql("PRAGMA foreign_key_check").fetchall() == []
        assert conn.exec_driver_sql("PRAGMA foreign_keys").scalar() == 1
    insert_clip(old_db, 2, "approved", 0, 180_000)
    # bahan 10 menit boleh asalkan hasil ≤ 3 menit
    insert_clip(old_db, 3, "approved", 0, 600_000, cut=420_000)
    run(old_db, "UPDATE clip_layers SET duration_ms = 600000")
    for bad in ((4, "approved", 0, 180_001), (5, "approved", 0, 600_001, 500_000),
                (6, "approved", 0, 600_000, 419_999), (7, "approved", 0, 14_999),
                (8, "approved", 0, 60_000, 45_001)):
        with pytest.raises(IntegrityError):
            insert_clip(old_db, *bad)
    insert_clip(old_db, 9, "candidate", 0, 900_000)  # kandidat tetap bebas
    # constraint & foreign key lain tetap bekerja
    with pytest.raises(IntegrityError):
        run(old_db, "UPDATE clips SET status = 'rendered' WHERE id = 1")
    run(old_db, "DELETE FROM clips WHERE id = 1")
    assert snapshot(old_db)["clip_layers"] == []


def test_downgrade_restores_old_limit_or_refuses(old_db):
    upgrade(old_db)
    downgrade(old_db, "0006")
    with pytest.raises(IntegrityError):
        insert_clip(old_db, 2, "approved", 0, 120_000)
    upgrade(old_db)
    insert_clip(old_db, 2, "approved", 0, 120_000)
    with pytest.raises(RuntimeError, match="integrity_check"):
        downgrade(old_db, "0006")
    insert_clip(old_db, 3, "approved", 0, 150_000)  # downgrade batal: aturan baru masih berlaku
