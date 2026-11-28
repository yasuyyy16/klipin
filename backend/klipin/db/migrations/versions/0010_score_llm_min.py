"""Tambah kunci pengaturan `score_llm_min` default 50 (BR-006, keputusan #83).

Kandidat Klip `auto` yang sudah dinilai LLM wajib punya Skor LLM >= nilai ini; JSON `null`
mematikan aturan. Dikalibrasi dari Set Evaluasi T-062.

Revision ID: 0010
Revises: 0009
"""

from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("INSERT OR IGNORE INTO settings (key, value) VALUES ('score_llm_min', '50')")


def downgrade() -> None:
    op.execute("DELETE FROM settings WHERE key = 'score_llm_min'")
