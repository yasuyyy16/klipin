"""Penjelajah file lokal read-only metadata untuk P-09 (FR-002, TC-073).

Hanya mengembalikan nama, ukuran, dan waktu ubah folder serta file video
(mp4/mkv/mov/webm). Symlink tidak diikuti dan isi file tidak pernah dibaca.
"""

import os
import stat
import string
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from klipin.api.errors import ApiError

VIDEO_EXTENSIONS = frozenset({".mp4", ".mkv", ".mov", ".webm"})
MAX_LOCAL_FILE_BYTES = 20_000_000_000  # 20 GB desimal (selaras format ukuran di UI)


def _iso_mtime(mtime: float) -> str:
    return datetime.fromtimestamp(mtime, tz=UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _root_entries() -> list[dict[str, Any]]:
    entries: list[dict[str, Any]] = []
    home = Path.home()
    try:
        st = os.lstat(home)
        if stat.S_ISDIR(st.st_mode):
            entries.append({
                "name": f"Home ({home.name or str(home)})",
                "path": str(home),
                "type": "dir",
                "size": None,
                "modified_at": _iso_mtime(st.st_mtime),
            })
    except OSError:
        pass

    if os.name == "nt":
        listdrives = getattr(os, "listdrives", None)
        drives = (
            list(listdrives())
            if callable(listdrives)
            else [f"{c}:\\" for c in string.ascii_uppercase if Path(f"{c}:\\").exists()]
        )
        for drv in drives:
            try:
                st = os.lstat(drv)
            except OSError:
                continue
            entries.append({
                "name": drv,
                "path": drv,
                "type": "dir",
                "size": None,
                "modified_at": _iso_mtime(st.st_mtime),
            })
    else:
        root = Path("/")
        try:
            st = os.lstat(root)
            entries.append({
                "name": "/",
                "path": "/",
                "type": "dir",
                "size": None,
                "modified_at": _iso_mtime(st.st_mtime),
            })
        except OSError:
            pass

    return entries


def list_directory(raw_path: str | None = None) -> dict[str, Any]:
    """Daftar folder dan file video (hanya metadata, tanpa mengikuti symlink)."""
    if raw_path is None or not raw_path.strip():
        return {"path": "", "parent": None, "entries": _root_entries()}

    target = Path(os.path.abspath(raw_path.strip()))
    try:
        st = os.lstat(target)
    except FileNotFoundError as exc:
        raise ApiError(404, "NOT_FOUND", "Folder tidak ditemukan.") from exc
    except PermissionError as exc:
        raise ApiError(400, "VALIDATION_ERROR", "Folder tidak bisa diakses.",
                       {"path": "Folder tidak bisa diakses."}) from exc
    except OSError as exc:
        raise ApiError(400, "VALIDATION_ERROR", "Path folder tidak valid.",
                       {"path": "Path folder tidak valid."}) from exc

    if stat.S_ISLNK(st.st_mode):
        raise ApiError(400, "VALIDATION_ERROR", "Symlink tidak diikuti.",
                       {"path": "Symlink tidak diikuti."})
    if not stat.S_ISDIR(st.st_mode):
        raise ApiError(400, "VALIDATION_ERROR", "Path bukan folder.",
                       {"path": "Path bukan folder."})

    dirs: list[dict[str, Any]] = []
    files: list[dict[str, Any]] = []
    try:
        with os.scandir(target) as it:
            for entry in it:
                try:
                    if entry.is_symlink():
                        continue
                    est = entry.stat(follow_symlinks=False)
                except OSError:
                    continue
                if stat.S_ISDIR(est.st_mode):
                    dirs.append({
                        "name": entry.name,
                        "path": str(Path(entry.path)),
                        "type": "dir",
                        "size": None,
                        "modified_at": _iso_mtime(est.st_mtime),
                    })
                elif stat.S_ISREG(est.st_mode):
                    if Path(entry.name).suffix.lower() not in VIDEO_EXTENSIONS:
                        continue
                    files.append({
                        "name": entry.name,
                        "path": str(Path(entry.path)),
                        "type": "file",
                        "size": int(est.st_size),
                        "modified_at": _iso_mtime(est.st_mtime),
                    })
    except PermissionError as exc:
        raise ApiError(400, "VALIDATION_ERROR", "Folder tidak bisa diakses.",
                       {"path": "Folder tidak bisa diakses."}) from exc
    except OSError as exc:
        raise ApiError(400, "VALIDATION_ERROR", "Folder tidak bisa dibaca.",
                       {"path": "Folder tidak bisa dibaca."}) from exc

    dirs.sort(key=lambda e: e["name"].casefold())
    files.sort(key=lambda e: e["name"].casefold())
    parent = "" if target.parent == target else str(target.parent)
    return {
        "path": str(target),
        "parent": parent,
        "entries": dirs + files,
    }
