"""Pustaka file media, lapisan edit per Klip, dan volume suara asli (FR-028, keputusan #69).

Revision ID: 0005
Revises: 0004
"""

from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None

STATEMENTS = (
    """
    CREATE TABLE media_assets (
      id          INTEGER PRIMARY KEY,
      kind        TEXT NOT NULL CHECK (kind IN ('image','audio','video')),
      name        TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
      ext         TEXT NOT NULL,
      size_bytes  INTEGER NOT NULL CHECK (size_bytes > 0),
      duration_ms INTEGER CHECK (duration_ms > 0),
      width       INTEGER,
      height      INTEGER,
      has_audio   INTEGER NOT NULL DEFAULT 0 CHECK (has_audio IN (0,1)),
      created_at  TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
      CHECK (kind = 'image' OR duration_ms IS NOT NULL)
    )
    """,
    """
    CREATE TABLE clip_layers (
      id            INTEGER PRIMARY KEY,
      clip_id       INTEGER NOT NULL REFERENCES clips(id) ON DELETE CASCADE,
      asset_id      INTEGER NOT NULL REFERENCES media_assets(id) ON DELETE RESTRICT,
      role          TEXT NOT NULL CHECK (role IN ('overlay','audio','intro','outro')),
      sort_order    INTEGER NOT NULL CHECK (sort_order >= 0),
      start_ms      INTEGER NOT NULL DEFAULT 0 CHECK (start_ms >= 0),
      duration_ms   INTEGER CHECK (duration_ms BETWEEN 100 AND 90000),
      trim_start_ms INTEGER NOT NULL DEFAULT 0 CHECK (trim_start_ms >= 0),
      fit           TEXT NOT NULL DEFAULT 'box' CHECK (fit IN ('box','full')),
      x_pct         REAL NOT NULL DEFAULT 50 CHECK (x_pct BETWEEN 0 AND 100),
      y_pct         REAL NOT NULL DEFAULT 50 CHECK (y_pct BETWEEN 0 AND 100),
      width_pct     REAL NOT NULL DEFAULT 40 CHECK (width_pct BETWEEN 5 AND 100),
      volume_pct    INTEGER NOT NULL DEFAULT 100 CHECK (volume_pct BETWEEN 0 AND 200),
      loop          INTEGER NOT NULL DEFAULT 0 CHECK (loop IN (0,1))
    )
    """,
    "CREATE INDEX ix_layers_clip ON clip_layers(clip_id, sort_order)",
    "CREATE INDEX ix_layers_asset ON clip_layers(asset_id)",
    ("CREATE UNIQUE INDEX ux_layers_bumper ON clip_layers(clip_id, role) "
    "WHERE role IN ('intro','outro')"),
    ("ALTER TABLE clips ADD COLUMN source_volume_pct INTEGER NOT NULL DEFAULT 100 "
    "CHECK (source_volume_pct BETWEEN 0 AND 200)"),
)


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE clip_layers")
    op.execute("DROP TABLE media_assets")
    op.execute("ALTER TABLE clips DROP COLUMN source_volume_pct")
