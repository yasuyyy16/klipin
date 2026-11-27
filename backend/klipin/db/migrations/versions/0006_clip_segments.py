"""Potongan video utama per Klip untuk editor timeline (FR-029, keputusan #70).

`cut_ms` = total bagian yang dibuang, disimpan agar durasi hasil ≥ 15 detik (BR-004) bisa dijaga
constraint database. Rentang luar [start_ms, end_ms] tetap dijaga constraint lama.

Revision ID: 0006
Revises: 0005
"""

from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("ALTER TABLE clips ADD COLUMN segments TEXT "
               "CHECK (segments IS NULL OR json_valid(segments))")
    op.execute(
        "ALTER TABLE clips ADD COLUMN cut_ms INTEGER NOT NULL DEFAULT 0 CHECK (cut_ms >= 0 "
        "AND (cut_ms = 0 OR (cut_ms < end_ms - start_ms AND (status IN ('candidate','rejected') "
        "OR end_ms - start_ms - cut_ms >= 15000))))"
    )


def downgrade() -> None:
    op.execute("ALTER TABLE clips DROP COLUMN cut_ms")
    op.execute("ALTER TABLE clips DROP COLUMN segments")
