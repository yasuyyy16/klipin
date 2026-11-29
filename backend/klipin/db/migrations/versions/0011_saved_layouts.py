"""Layout Tersimpan: susunan Klip bernama yang bisa diterapkan ke Klip lain (FR-030, K-84).

Revision ID: 0011
Revises: 0010
"""

from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

STATEMENTS = (
    """
    CREATE TABLE saved_layouts (
      id                 INTEGER PRIMARY KEY,
      name               TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 60),
      layout_preset_id   INTEGER NOT NULL REFERENCES layout_presets(id) ON DELETE RESTRICT,
      regions            TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(regions)),
      subtitle_style_id  INTEGER REFERENCES subtitle_styles(id) ON DELETE SET NULL,
      subtitle_placement TEXT NOT NULL DEFAULT '{}' CHECK (json_valid(subtitle_placement)),
      source_volume_pct  INTEGER NOT NULL DEFAULT 100 CHECK (source_volume_pct BETWEEN 0 AND 200),
      texts              TEXT NOT NULL DEFAULT '[]' CHECK (json_valid(texts)),
      created_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now')),
      updated_at         TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ','now'))
    )
    """,
    "CREATE UNIQUE INDEX ux_saved_layouts_name ON saved_layouts(lower(name))",
    "CREATE INDEX ix_saved_layouts_preset ON saved_layouts(layout_preset_id)",
    "CREATE INDEX ix_saved_layouts_style ON saved_layouts(subtitle_style_id)",
    """
    CREATE TABLE saved_layout_layers (
      id              INTEGER PRIMARY KEY,
      saved_layout_id INTEGER NOT NULL REFERENCES saved_layouts(id) ON DELETE CASCADE,
      asset_id        INTEGER NOT NULL REFERENCES media_assets(id) ON DELETE RESTRICT,
      role            TEXT NOT NULL CHECK (role IN ('overlay','audio','intro','outro')),
      sort_order      INTEGER NOT NULL CHECK (sort_order >= 0),
      start_ms        INTEGER NOT NULL DEFAULT 0 CHECK (start_ms >= 0),
      duration_ms     INTEGER CHECK (duration_ms BETWEEN 100 AND 600000),
      trim_start_ms   INTEGER NOT NULL DEFAULT 0 CHECK (trim_start_ms >= 0),
      fit             TEXT NOT NULL DEFAULT 'box' CHECK (fit IN ('box','full')),
      x_pct           REAL NOT NULL DEFAULT 50 CHECK (x_pct BETWEEN 0 AND 100),
      y_pct           REAL NOT NULL DEFAULT 50 CHECK (y_pct BETWEEN 0 AND 100),
      width_pct       REAL NOT NULL DEFAULT 40 CHECK (width_pct BETWEEN 5 AND 100),
      volume_pct      INTEGER NOT NULL DEFAULT 100 CHECK (volume_pct BETWEEN 0 AND 200),
      loop            INTEGER NOT NULL DEFAULT 0 CHECK (loop IN (0,1))
    )
    """,
    "CREATE INDEX ix_saved_layers_layout ON saved_layout_layers(saved_layout_id, sort_order)",
    "CREATE INDEX ix_saved_layers_asset ON saved_layout_layers(asset_id)",
)


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE saved_layout_layers")
    op.execute("DROP TABLE saved_layouts")
