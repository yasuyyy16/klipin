"""Tambah kunci pengaturan `queue_paused` default false (keputusan #85).

Saat true, Worker tidak mengambil Job baru; Job yang sedang berjalan tetap diselesaikan.

Revision ID: 0012
Revises: 0011
"""

from alembic import op

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('queue_paused', 'false')")


def downgrade() -> None:
    op.execute("DELETE FROM settings WHERE key = 'queue_paused'")
