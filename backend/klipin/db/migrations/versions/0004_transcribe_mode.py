"""Tambah kunci pengaturan `transcribe_mode` default `'candidates'` (keputusan #60).

Revision ID: 0004
Revises: 0003
"""

from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES ('transcribe_mode', '\"candidates\"')"
    )


def downgrade() -> None:
    op.execute("DELETE FROM settings WHERE key = 'transcribe_mode'")
