"""Beberapa Akun Unggah per platform, satu ditandai bawaan (keputusan #96).

Revision ID: 0014
Revises: 0013
"""

from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None

# Satu akun per platform: `connected` lebih dulu, lalu `needs_reauth` terbaru.
KEEP = ("SELECT id FROM (SELECT id, row_number() OVER (PARTITION BY platform "
        "ORDER BY {first}account_status, id DESC) AS n FROM upload_accounts "
        "WHERE account_status IN ('connected','needs_reauth')) WHERE n = 1")


def upgrade() -> None:
    op.execute("ALTER TABLE upload_accounts ADD COLUMN is_default INTEGER NOT NULL DEFAULT 0 "
               "CHECK (is_default IN (0,1))")
    op.execute("DROP INDEX ux_accounts_one_connected")
    op.execute(f"UPDATE upload_accounts SET is_default = 1 WHERE id IN ({KEEP.format(first='')})")
    op.execute("CREATE UNIQUE INDEX ux_accounts_one_default ON upload_accounts(platform) "
               "WHERE is_default = 1")


def downgrade() -> None:
    op.execute("UPDATE upload_accounts SET account_status = 'disconnected' "
               f"WHERE id NOT IN ({KEEP.format(first='is_default DESC, ')})")
    op.execute("DROP INDEX ux_accounts_one_default")
    op.execute("ALTER TABLE upload_accounts DROP COLUMN is_default")
    op.execute("CREATE UNIQUE INDEX ux_accounts_one_connected ON upload_accounts(platform) "
               "WHERE account_status = 'connected'")
