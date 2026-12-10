"""Rasio hasil & area crop per Klip dan Layout Tersimpan (keputusan #87).

`aspect_ratio` '9:16' (bawaan, perilaku lama) atau '16:9'; `frame_crop` NULL = seluruh frame.

Revision ID: 0013
Revises: 0012
"""

from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None

TABLES = ("clips", "saved_layouts")


def upgrade() -> None:
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} ADD COLUMN aspect_ratio TEXT NOT NULL DEFAULT '9:16' "
                   "CHECK (aspect_ratio IN ('9:16','16:9'))")
        op.execute(f"ALTER TABLE {table} ADD COLUMN frame_crop TEXT "
                   "CHECK (frame_crop IS NULL OR json_valid(frame_crop))")


def downgrade() -> None:
    for table in TABLES:
        op.execute(f"ALTER TABLE {table} DROP COLUMN frame_crop")
        op.execute(f"ALTER TABLE {table} DROP COLUMN aspect_ratio")
