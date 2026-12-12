"""Naskah faceless (ide, naskah per adegan) dan tugas LLM `write_script` (keputusan #98).

Revision ID: 0015
Revises: 0014
"""

from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("""
        CREATE TABLE scripts (
          id             INTEGER PRIMARY KEY,
          topic          TEXT NOT NULL CHECK (length(topic) BETWEEN 1 AND 200),
          notes          TEXT NOT NULL DEFAULT '' CHECK (length(notes) <= 1000),
          language       TEXT NOT NULL DEFAULT 'id' CHECK (language IN ('id','en')),
          target_seconds INTEGER NOT NULL DEFAULT 60 CHECK (target_seconds BETWEEN 15 AND 180),
          status         TEXT NOT NULL DEFAULT 'idea'
                         CHECK (status IN ('idea','review','approved','rejected')),
          title          TEXT NOT NULL DEFAULT '' CHECK (length(title) <= 100),
          scenes         TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(scenes)),
          writing_since  TEXT,
          last_error     TEXT,
          created_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
          updated_at     TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
          CHECK (status = 'idea' OR json_array_length(scenes) >= 1)
        )
    """)
    # json_set dengan NULL menulis null JSON, jadi model yang belum dipilih tetap null.
    op.execute("UPDATE settings SET value = json_set(value, '$.write_script', "
               "json_extract(value, '$.write_captions')) WHERE key = 'llm_models'")


def downgrade() -> None:
    op.execute("UPDATE settings SET value = json_remove(value, '$.write_script') "
               "WHERE key = 'llm_models'")
    op.execute("DROP TABLE scripts")
