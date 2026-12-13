"""Alur otomatis video faceless dan Unggahan milik Naskah (keputusan #101).

Revision ID: 0018
Revises: 0017
"""

import json

from alembic import op

from klipin.db.migrate import replace_in_table_sql

revision = "0018"
down_revision = "0017"
branch_labels = None
depends_on = None

AUTOMATION = {"enabled": False, "days": [0, 2, 4], "times": ["19:00"], "theme": "",
              "require_approval": True, "platforms": ["youtube", "tiktok"],
              "youtube_visibility": "private", "language": "id", "target_seconds": 60,
              "palette": "navy"}
UPLOADS = [
    ("clip_id                INTEGER NOT NULL REFERENCES clips(id)",
     "clip_id                INTEGER REFERENCES clips(id)"),
    ("CHECK (mode = 'manual' OR status <> 'uploaded' OR external_post_id IS NOT NULL)",
     ("CHECK (mode = 'manual' OR status <> 'uploaded' OR external_post_id IS NOT NULL), "
     "CHECK ((clip_id IS NULL) <> (script_id IS NULL))")),
]


def upgrade() -> None:
    op.execute("ALTER TABLE uploads ADD COLUMN script_id INTEGER "
               "REFERENCES scripts(id) ON DELETE CASCADE")
    replace_in_table_sql("uploads", UPLOADS)
    op.execute("CREATE INDEX ix_uploads_script ON uploads(script_id)")
    op.execute("CREATE UNIQUE INDEX ux_uploads_script_active ON uploads(script_id, platform) "
               "WHERE script_id IS NOT NULL AND status IN ('pending','uploading','uploaded')")
    op.execute("""
        CREATE TABLE automation_runs (
          id               INTEGER PRIMARY KEY,
          script_id        INTEGER REFERENCES scripts(id) ON DELETE SET NULL,
          job_id           INTEGER REFERENCES jobs(id) ON DELETE SET NULL,
          "trigger"        TEXT NOT NULL CHECK ("trigger" IN ('schedule','manual')),
          scheduled_for    TEXT UNIQUE,
          step             TEXT NOT NULL DEFAULT 'idea' CHECK (step IN
                           ('idea','script','voice','animate','render','approve','upload','done')),
          status           TEXT NOT NULL DEFAULT 'queued' CHECK (status IN
                           ('queued','running','waiting','succeeded','failed','cancelled')),
          attempts         INTEGER NOT NULL DEFAULT 0,
          upload_round     INTEGER NOT NULL DEFAULT 0,
          topic_from_theme INTEGER NOT NULL DEFAULT 0 CHECK (topic_from_theme IN (0,1)),
          approved_at      TEXT,
          error_message    TEXT,
          created_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
          updated_at       TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
          CHECK (("trigger" = 'schedule') = (scheduled_for IS NOT NULL))
        )
    """)
    op.execute("CREATE INDEX ix_automation_runs_status ON automation_runs(status)")
    op.get_bind().exec_driver_sql(
        "INSERT OR IGNORE INTO settings (key, value) VALUES ('automation', ?)",
        (json.dumps(AUTOMATION, separators=(",", ":")),))


def downgrade() -> None:
    op.execute("DELETE FROM settings WHERE key = 'automation'")
    op.execute("DROP TABLE automation_runs")
    op.execute("DELETE FROM uploads WHERE script_id IS NOT NULL")
    op.execute("DROP INDEX ux_uploads_script_active")
    op.execute("DROP INDEX ix_uploads_script")
    replace_in_table_sql("uploads", [(new, old) for old, new in UPLOADS])
    op.execute("ALTER TABLE uploads DROP COLUMN script_id")
