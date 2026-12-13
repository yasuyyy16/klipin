"""Animasi adegan Naskah dari LLM, palet per Naskah, dan Job `animate_script` (keputusan #100).

Revision ID: 0017
Revises: 0016
"""

from alembic import op

from klipin.db.migrate import replace_in_table_sql

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None

CHECKS = [
    ("'voice_script','render_script')),", "'voice_script','render_script','animate_script')),"),
    ("CHECK (job_type IN ('upload','voice_script','render_script') OR",
     "CHECK (job_type IN ('upload','voice_script','render_script','animate_script') OR"),
    ("CHECK (job_type NOT IN ('voice_script','render_script') OR",
     "CHECK (job_type NOT IN ('voice_script','render_script','animate_script') OR"),
]


def upgrade() -> None:
    replace_in_table_sql("jobs", CHECKS)
    # AUTOINCREMENT: id animasi ikut menentukan `render_key`, jadi tidak boleh dipakai ulang.
    op.execute("""
        CREATE TABLE script_animations (
          id         INTEGER PRIMARY KEY AUTOINCREMENT,
          script_id  INTEGER NOT NULL REFERENCES scripts(id) ON DELETE CASCADE,
          source     TEXT NOT NULL CHECK (json_valid(source)),
          frames     INTEGER NOT NULL CHECK (frames > 0),
          created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
        )
    """)
    op.execute("CREATE INDEX ix_script_animations_script ON script_animations(script_id)")
    op.execute("ALTER TABLE scripts ADD COLUMN palette TEXT NOT NULL DEFAULT 'navy' "
               "CHECK (palette IN ('navy','forest','maroon','paper'))")
    op.execute("UPDATE settings SET value = json_set(value, '$.animate_scene', "
               "json_extract(value, '$.write_script')) WHERE key = 'llm_models'")


def downgrade() -> None:
    op.execute("UPDATE settings SET value = json_remove(value, '$.animate_scene') "
               "WHERE key = 'llm_models'")
    op.execute("DELETE FROM jobs WHERE job_type = 'animate_script'")
    op.execute("ALTER TABLE scripts DROP COLUMN palette")
    op.execute("DROP TABLE script_animations")
    replace_in_table_sql("jobs", [(new, old) for old, new in CHECKS])
