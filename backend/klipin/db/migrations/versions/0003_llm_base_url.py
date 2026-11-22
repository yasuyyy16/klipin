"""Tambah kunci pengaturan `llm_base_url` untuk endpoint OpenAI-compatible (K-56).

Revision ID: 0003
Revises: 0002
"""

from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "INSERT OR IGNORE INTO settings (key, value) VALUES ('llm_base_url', 'null')"
    )


def downgrade() -> None:
    op.execute("DELETE FROM settings WHERE key = 'llm_base_url'")
