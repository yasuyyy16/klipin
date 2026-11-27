"""Kecepatan per potongan (FR-029, keputusan #77): `cut_ms` boleh negatif, BR-004 dari hasil.

`cut_ms` = rentang sumber - durasi hasil. Potongan yang diperlambat (0,5x) membuat hasil lebih
panjang dari rentang sumbernya, jadi `cut_ms` bisa negatif sampai -(end_ms - start_ms). Batas
BR-004 tetap dijaga karena CHECK memakai `end_ms - start_ms - cut_ms` (= durasi hasil).

Tabel TIDAK dibangun ulang (lihat 0007): teks CHECK diubah di tempat lewat `writable_schema`.

Revision ID: 0009
Revises: 0008
"""

from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

OLD_CUT_CHECK = ("CHECK (cut_ms >= 0 AND (cut_ms = 0 OR (cut_ms < end_ms - start_ms AND "
                 "(status IN ('candidate','rejected') OR end_ms - start_ms - cut_ms >= 15000))))")
NEW_CUT_CHECK = ("CHECK (cut_ms >= start_ms - end_ms AND (cut_ms = 0 OR (cut_ms < end_ms "
                 "- start_ms AND (status IN ('candidate','rejected') OR end_ms - start_ms - cut_ms >= 15000))))")
# BR-004 dihitung dari durasi hasil: bahan 10 dtk pada 0,5x = hasil 20 dtk, sah
OLD_CLIP_CHECK = ("CHECK (status IN ('candidate','rejected') OR ((end_ms - start_ms) "
                  "BETWEEN 15000 AND 600000 AND end_ms - start_ms - cut_ms <= 180000))")
NEW_CLIP_CHECK = ("CHECK (status IN ('candidate','rejected') OR ((end_ms - start_ms) <= 600000 "
                  "AND end_ms - start_ms - cut_ms BETWEEN 15000 AND 180000))")


def _replace_checks(pairs: list[tuple[str, str]]) -> None:
    conn = op.get_bind()
    sql = conn.exec_driver_sql(
        "SELECT sql FROM sqlite_schema WHERE type = 'table' AND name = 'clips'").scalar()
    if sql is None or any(sql.count(old) != 1 for old, _ in pairs):
        raise RuntimeError("Definisi tabel clips tidak sesuai dugaan; migrasi dibatalkan.")
    for old, new in pairs:
        sql = sql.replace(old, new)
    version = conn.exec_driver_sql("PRAGMA schema_version").scalar()
    conn.exec_driver_sql("PRAGMA writable_schema = ON")
    try:
        conn.exec_driver_sql(
            "UPDATE sqlite_schema SET sql = ? WHERE type = 'table' AND name = 'clips'",
            (sql,))
        conn.exec_driver_sql(f"PRAGMA schema_version = {int(version) + 1}")
    finally:
        conn.exec_driver_sql("PRAGMA writable_schema = RESET")  # sekaligus memuat ulang skema
    rows = [r[0] for r in conn.exec_driver_sql("PRAGMA integrity_check").all()]
    if rows != ["ok"]:
        raise RuntimeError(f"integrity_check gagal setelah ubah skema: {rows[:3]}")


def upgrade() -> None:
    _replace_checks([(OLD_CUT_CHECK, NEW_CUT_CHECK), (OLD_CLIP_CHECK, NEW_CLIP_CHECK)])


def downgrade() -> None:
    # gagal (dan batal) bila sudah ada Klip yang diperlambat
    _replace_checks([(NEW_CUT_CHECK, OLD_CUT_CHECK), (NEW_CLIP_CHECK, OLD_CLIP_CHECK)])
