"""Longgarkan BR-004: hasil 15 dtk–3 menit, rentang video sumber ≤ 10 menit (keputusan #71).

Tabel TIDAK dibangun ulang: `DROP TABLE clips` dengan foreign key aktif akan ikut menghapus
baris anak (jobs, cam_regions, uploads, clip_layers). Dipakai prosedur resmi SQLite untuk
melonggarkan CHECK (https://sqlite.org/lang_altertable.html §7): teks skema diubah di tempat,
isi tabel tidak disentuh, lalu `integrity_check` memastikan skema & data tetap valid.

Revision ID: 0007
Revises: 0006
"""

from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None

OLD_CLIP_CHECK = ("CHECK (status IN ('candidate','rejected') OR (end_ms - start_ms) "
                  "BETWEEN 15000 AND 90000)")
NEW_CLIP_CHECK = ("CHECK (status IN ('candidate','rejected') OR ((end_ms - start_ms) "
                  "BETWEEN 15000 AND 600000 AND end_ms - start_ms - cut_ms <= 180000))")
OLD_LAYER_CHECK = "CHECK (duration_ms BETWEEN 100 AND 90000)"
NEW_LAYER_CHECK = "CHECK (duration_ms BETWEEN 100 AND 600000)"


def _replace_check(table: str, old: str, new: str) -> None:
    conn = op.get_bind()
    sql = conn.exec_driver_sql(
        "SELECT sql FROM sqlite_schema WHERE type = 'table' AND name = ?", (table,)).scalar()
    if sql is None or sql.count(old) != 1:
        raise RuntimeError(f"Definisi tabel {table} tidak sesuai dugaan; migrasi dibatalkan.")
    version = conn.exec_driver_sql("PRAGMA schema_version").scalar()
    conn.exec_driver_sql("PRAGMA writable_schema = ON")
    try:
        conn.exec_driver_sql(
            "UPDATE sqlite_schema SET sql = ? WHERE type = 'table' AND name = ?",
            (sql.replace(old, new), table))
        conn.exec_driver_sql(f"PRAGMA schema_version = {int(version) + 1}")
    finally:
        conn.exec_driver_sql("PRAGMA writable_schema = RESET")  # sekaligus memuat ulang skema


def _verify() -> None:
    rows = [r[0] for r in op.get_bind().exec_driver_sql("PRAGMA integrity_check").all()]
    if rows != ["ok"]:
        raise RuntimeError(f"integrity_check gagal setelah ubah skema: {rows[:3]}")


def upgrade() -> None:
    _replace_check("clips", OLD_CLIP_CHECK, NEW_CLIP_CHECK)
    _replace_check("clip_layers", OLD_LAYER_CHECK, NEW_LAYER_CHECK)
    _verify()


def downgrade() -> None:
    # gagal (dan batal) bila sudah ada Klip atau lapisan yang melebihi batas lama
    _replace_check("clips", NEW_CLIP_CHECK, OLD_CLIP_CHECK)
    _replace_check("clip_layers", NEW_LAYER_CHECK, OLD_LAYER_CHECK)
    _verify()
