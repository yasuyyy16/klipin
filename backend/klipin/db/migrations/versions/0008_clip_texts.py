"""Teks bebas per Klip di editor timeline (FR-029, keputusan #76).

Revision ID: 0008
Revises: 0007
"""

from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None

STATEMENTS = (
    """
    CREATE TABLE clip_texts (
      id            INTEGER PRIMARY KEY,
      clip_id       INTEGER NOT NULL REFERENCES clips(id) ON DELETE CASCADE,
      sort_order    INTEGER NOT NULL CHECK (sort_order >= 0),
      text          TEXT NOT NULL CHECK (length(text) BETWEEN 1 AND 200),
      start_ms      INTEGER NOT NULL DEFAULT 0 CHECK (start_ms >= 0),
      duration_ms   INTEGER NOT NULL CHECK (duration_ms BETWEEN 100 AND 600000),
      x_pct         REAL NOT NULL DEFAULT 50 CHECK (x_pct BETWEEN 0 AND 100),
      y_pct         REAL NOT NULL DEFAULT 20 CHECK (y_pct BETWEEN 0 AND 100),
      font_size     INTEGER NOT NULL DEFAULT 80 CHECK (font_size BETWEEN 24 AND 200),
      color         TEXT NOT NULL DEFAULT '#FFFFFF' CHECK (color GLOB '#[0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f]'),
      outline_color TEXT NOT NULL DEFAULT '#000000' CHECK (outline_color GLOB '#[0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f]'),
      outline_width INTEGER NOT NULL DEFAULT 4 CHECK (outline_width BETWEEN 0 AND 12)
    )
    """,
    "CREATE INDEX ix_texts_clip ON clip_texts(clip_id, sort_order)",
)


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE clip_texts")
