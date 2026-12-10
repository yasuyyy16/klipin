"""Migrasi 0013: rasio hasil & area crop per Klip dan Layout Tersimpan (keputusan #87)."""

import pytest
from sqlalchemy.exc import IntegrityError

from klipin.db.migrate import upgrade
from klipin.db.session import make_engine


def run(engine, sql: str):
    with engine.begin() as conn:
        result = conn.exec_driver_sql(sql)
        return result.fetchall() if result.returns_rows else None


@pytest.fixture
def db(tmp_path):
    engine = make_engine(tmp_path / "home")
    upgrade(engine, "0012")
    run(engine, "INSERT INTO source_streams (id, source_type, platform, source_url, title) "
                "VALUES (1, 'vod_url', 'youtube', 'https://youtu.be/x', 'Stream')")
    run(engine, "INSERT INTO clips (id, source_stream_id, origin, start_ms, end_ms, "
                "layout_preset_id, subtitle_style_id) VALUES (1, 1, 'auto', 0, 60000, 1, 1)")
    run(engine, "INSERT INTO saved_layouts (id, name, layout_preset_id) VALUES (1, 'L', 1)")
    upgrade(engine, "head")
    yield engine
    engine.dispose()


def test_0013_adds_aspect_ratio_with_default(db):
    assert run(db, "SELECT aspect_ratio, frame_crop FROM clips") == [("9:16", None)]
    assert run(db, "SELECT aspect_ratio, frame_crop FROM saved_layouts") == [("9:16", None)]


@pytest.mark.parametrize("table", ["clips", "saved_layouts"])
def test_0013_checks_enum_and_json(db, table):
    with pytest.raises(IntegrityError):
        run(db, f"UPDATE {table} SET aspect_ratio = '1:1'")
    with pytest.raises(IntegrityError):
        run(db, f"UPDATE {table} SET frame_crop = 'bukan json'")
    run(db, f"UPDATE {table} SET aspect_ratio = '16:9', "
            """frame_crop = '{"x":0,"y":0,"w":1,"h":1}'""")
