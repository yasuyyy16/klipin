"""Produksi video faceless: Job suara & render per Naskah, cache suara (keputusan #99).

CHECK tabel `jobs` diganti di tempat dengan cara migrasi 0007, bukan dibangun ulang.

Revision ID: 0016
Revises: 0015
"""

import json

from alembic import op

from klipin.db.migrate import replace_in_table_sql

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


def upgrade() -> None:
    op.execute("ALTER TABLE jobs ADD COLUMN script_id INTEGER "
               "REFERENCES scripts(id) ON DELETE CASCADE")
    replace_in_table_sql("jobs", CHECKS)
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
    replace_in_table_sql("jobs", [(new, old) for old, new in CHECKS])
    op.execute("ALTER TABLE jobs DROP COLUMN script_id")
