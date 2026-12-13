import re
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import Engine

MIGRATIONS_DIR = Path(__file__).resolve().parent / "migrations"


def alembic_config() -> Config:
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    return cfg


def upgrade(engine: Engine, revision: str = "head") -> None:
    cfg = alembic_config()
    with engine.begin() as conn:
        cfg.attributes["connection"] = conn
        command.upgrade(cfg, revision)


def replace_in_table_sql(table: str, pairs: list[tuple[str, str]]) -> None:
    """Ganti teks CHECK tabel di tempat (prosedur resmi SQLite, lihat migrasi 0007).

    Dipanggil dari dalam migrasi. Tabel tidak dibangun ulang, jadi baris anaknya tidak ikut
    terhapus lewat ON DELETE CASCADE."""
    from alembic import op

    conn = op.get_bind()
    sql = conn.exec_driver_sql(
        "SELECT sql FROM sqlite_schema WHERE type = 'table' AND name = ?", (table,)).scalar()
    for old, new in pairs:
        if sql is None or sql.count(old) != 1:
            raise RuntimeError(f"Definisi tabel {table} tidak sesuai dugaan; migrasi dibatalkan.")
        sql = sql.replace(old, new)
    version = conn.exec_driver_sql("PRAGMA schema_version").scalar()
    conn.exec_driver_sql("PRAGMA writable_schema = ON")
    try:
        conn.exec_driver_sql(
            "UPDATE sqlite_schema SET sql = ? WHERE type = 'table' AND name = ?", (sql, table))
        conn.exec_driver_sql(f"PRAGMA schema_version = {int(version) + 1}")
    finally:
        conn.exec_driver_sql("PRAGMA writable_schema = RESET")  # sekaligus memuat ulang skema
    rows = [r[0] for r in conn.exec_driver_sql("PRAGMA integrity_check").all()]
    if rows != ["ok"]:
        raise RuntimeError(f"integrity_check gagal setelah ubah skema: {rows[:3]}")


def sql_statements(path: Path) -> list[str]:
    """Pecah file SQL per pernyataan (driver sqlite3 menolak banyak pernyataan sekaligus)."""
    parts = re.split(r";[ \t]*(?:--[^\n]*)?\n", path.read_text(encoding="utf-8"))
    return [p for p in parts if re.sub(r"--[^\n]*", "", p).strip()]


def execute_sql_file(path: Path) -> None:
    """Dipanggil dari dalam migrasi Alembic."""
    from alembic import op

    conn = op.get_bind()
    for stmt in sql_statements(path):
        conn.exec_driver_sql(stmt)
