"""Produksi video faceless: Job suara & render per Naskah, cache suara (keputusan #99).

CHECK tabel `jobs` diganti di tempat dengan cara migrasi 0007, bukan dibangun ulang.

Revision ID: 0016
Revises: 0015
"""

import json

from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None

TTS_VOICES = {"id": "edge-tts/id-ID-ArdiNeural", "en": "edge-tts/en-US-AndrewNeural"}
CHECKS = [
    ("'score_highlights','render','upload')),",
     "'score_highlights','render','upload','voice_script','render_script')),"),
    ("CHECK (job_type = 'upload' OR source_stream_id IS NOT NULL),",
     ("CHECK (job_type IN ('upload','voice_script','render_script') OR source_stream_id IS NOT NULL),"
     " CHECK (job_type NOT IN ('voice_script','render_script') OR script_id IS NOT NULL),")),
]
SCRIPT_COLUMNS = {
    "subtitle_style_id": "INTEGER REFERENCES subtitle_styles(id) ON DELETE SET NULL",
    "output_video_path": "TEXT",
    "output_srt_path": "TEXT",
    "output_duration_ms": "INTEGER",
    "rendered_at": "TEXT",
    "render_key": "TEXT",
}


def _replace_checks(pairs: list[tuple[str, str]]) -> None:
    conn = op.get_bind()
    sql = conn.exec_driver_sql(
        "SELECT sql FROM sqlite_schema WHERE type = 'table' AND name = 'jobs'").scalar()
    for old, new in pairs:
        if sql is None or sql.count(old) != 1:
            raise RuntimeError("Definisi tabel jobs tidak sesuai dugaan; migrasi dibatalkan.")
        sql = sql.replace(old, new)
    version = conn.exec_driver_sql("PRAGMA schema_version").scalar()
    conn.exec_driver_sql("PRAGMA writable_schema = ON")
    try:
        conn.exec_driver_sql(
            "UPDATE sqlite_schema SET sql = ? WHERE type = 'table' AND name = 'jobs'", (sql,))
        conn.exec_driver_sql(f"PRAGMA schema_version = {int(version) + 1}")
    finally:
        conn.exec_driver_sql("PRAGMA writable_schema = RESET")  # sekaligus memuat ulang skema
    rows = [r[0] for r in conn.exec_driver_sql("PRAGMA integrity_check").all()]
    if rows != ["ok"]:
        raise RuntimeError(f"integrity_check gagal setelah ubah skema: {rows[:3]}")


def upgrade() -> None:
    op.execute("ALTER TABLE jobs ADD COLUMN script_id INTEGER "
               "REFERENCES scripts(id) ON DELETE CASCADE")
    _replace_checks(CHECKS)
    op.execute("CREATE INDEX ix_jobs_script ON jobs(script_id)")
    op.execute("CREATE UNIQUE INDEX ux_jobs_script_active ON jobs(script_id) "
               "WHERE script_id IS NOT NULL AND status IN ('queued','running')")
    op.execute("""
        CREATE TABLE script_voices (
          id          INTEGER PRIMARY KEY,
          script_id   INTEGER NOT NULL REFERENCES scripts(id) ON DELETE CASCADE,
          voice_key   TEXT NOT NULL,
          duration_ms INTEGER NOT NULL CHECK (duration_ms > 0),
          created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
          UNIQUE (script_id, voice_key)
        )
    """)
    for name, ddl in SCRIPT_COLUMNS.items():
        op.execute(f"ALTER TABLE scripts ADD COLUMN {name} {ddl}")
    op.get_bind().exec_driver_sql(
        "INSERT OR IGNORE INTO settings (key, value) VALUES ('tts_voices', ?)",
        (json.dumps(TTS_VOICES, separators=(",", ":")),))


def downgrade() -> None:
    op.execute("DELETE FROM settings WHERE key = 'tts_voices'")
    op.execute("DELETE FROM jobs WHERE script_id IS NOT NULL")
    for name in reversed(SCRIPT_COLUMNS):
        op.execute(f"ALTER TABLE scripts DROP COLUMN {name}")
    op.execute("DROP TABLE script_voices")
    op.execute("DROP INDEX ux_jobs_script_active")
    op.execute("DROP INDEX ix_jobs_script")
    _replace_checks([(new, old) for old, new in CHECKS])
    op.execute("ALTER TABLE jobs DROP COLUMN script_id")
