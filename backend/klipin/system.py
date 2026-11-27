"""Pemeliharaan sistem: perbarui yt-dlp, cookies.txt opsional, & buka folder di file manager OS (04-arsitektur.md §8.4, 06-api.md)."""

import os
import shutil
import subprocess
import sys
from datetime import UTC, datetime
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

import structlog
from sqlalchemy.orm import Session

from klipin import app_settings
from klipin.api.errors import ApiError
from klipin.config import ROOT_DIR, get_config
from klipin.db.models import Clip, SourceStream
from klipin.media.ytdlp import cookies_path

log = structlog.get_logger(__name__)
UPDATE_TIMEOUT_S = 180
COOKIES_MAX_BYTES = 5 * 1024 * 1024
RESTART_NOTE = "Mulai ulang Klipin agar versi baru dipakai."


class UpdateError(Exception):
    """Pembaruan gagal; pesan untuk Pengguna, detail teknis di log."""


def ytdlp_version() -> str | None:
    try:
        return version("yt-dlp")
    except PackageNotFoundError:
        return None


def update_ytdlp() -> dict:
    before = ytdlp_version()
    if get_config().klipin_providers == "fake":
        return {"updated": False, "version_before": before, "version_after": before,
                "message": "Mode uji (KLIPIN_PROVIDERS=fake): yt-dlp tidak diperbarui."}
    uv = shutil.which("uv")
    if uv is None:
        raise UpdateError("uv tidak ditemukan. Pasang uv lalu coba lagi.")
    # `uv run` menyelaraskan venv dengan uv.lock, jadi versi baru harus masuk ke lock.
    # --no-install-project: klipin.exe sedang dipakai proses ini (terkunci di Windows).
    for args in ([uv, "lock", "--upgrade-package", "yt-dlp"],
                 [uv, "sync", "--no-install-project", "--inexact"]):
        try:
            result = subprocess.run(args, cwd=ROOT_DIR, capture_output=True, text=True,
                                    timeout=UPDATE_TIMEOUT_S, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            log.error("update yt-dlp gagal", cmd=args[1], error=str(exc))
            raise UpdateError("Gagal memperbarui yt-dlp. Detail ada di log.") from exc
        if result.returncode != 0:
            log.error("update yt-dlp gagal", cmd=args[1], stderr=result.stderr[-2000:])
            raise UpdateError("Gagal memperbarui yt-dlp. Periksa koneksi internet; detail ada di log.")
    after = ytdlp_version()
    updated = after != before
    message = f"yt-dlp diperbarui ke {after}. {RESTART_NOTE}" if updated \
        else f"yt-dlp sudah versi terbaru ({after})."
    log.info("update yt-dlp", before=before, after=after)
    return {"updated": updated, "version_before": before, "version_after": after,
            "message": message}


def file_manager_command(path: Path, *, select_file: bool, platform: str = sys.platform) -> list[str]:
    """Bangun perintah file manager OS untuk membuka folder atau menyorot file render."""
    resolved = path.resolve()
    if platform.startswith("win"):
        return ["explorer.exe", f"/select,{resolved}" if select_file else str(resolved)]
    if platform == "darwin":
        return ["open", "-R", str(resolved)] if select_file else ["open", str(resolved)]
    target_dir = resolved.parent if select_file else resolved
    return ["xdg-open", str(target_dir)]


def _spawn_file_manager(cmd: list[str]) -> None:
    subprocess.Popen(cmd)


def open_folder(
    session: Session,
    target: str,
    *,
    clip_id: int | None = None,
    stream_id: int | None = None,
) -> dict:
    """Buka folder output, hasil render Klip terpilih, atau folder kerja Stream di OS (FR-018, FR-025)."""
    cfg = get_config()
    if target == "output":
        out_setting = app_settings.value(session.connection(), "output_dir")
        folder = app_settings.output_dir(cfg.klipin_home, out_setting)
        if not folder.is_dir():
            raise ApiError(404, "NOT_FOUND", "Folder output belum tersedia.")
        cmd = file_manager_command(folder, select_file=False)
    elif target == "clip":
        clip = session.get(Clip, clip_id)
        if clip is None:
            raise ApiError(404, "NOT_FOUND", "Klip tidak ditemukan.")
        if not clip.output_video_path or not Path(clip.output_video_path).is_file():
            raise ApiError(404, "NOT_FOUND", "Klip belum dirender.")
        cmd = file_manager_command(Path(clip.output_video_path), select_file=True)
    elif target == "stream":
        stream = session.get(SourceStream, stream_id)
        if stream is None:
            raise ApiError(404, "NOT_FOUND", "Stream Sumber tidak ditemukan.")
        folder = cfg.klipin_home / "streams" / str(stream.id)
        if not folder.is_dir():
            raise ApiError(404, "NOT_FOUND", "Folder stream belum tersedia.")
        cmd = file_manager_command(folder, select_file=False)
    else:
        raise ApiError(400, "VALIDATION_ERROR", "Target folder tidak valid.", {"target": "Target tidak valid."})

    if cfg.klipin_providers != "fake":
        try:
            _spawn_file_manager(cmd)
        except OSError as exc:
            log.error("buka folder gagal", target=target, error=str(exc))
            raise ApiError(500, "INTERNAL_ERROR", "Gagal membuka folder di sistem.") from exc
    return {"opened": True}


def _is_valid_netscape_cookies(content: str) -> bool:
    """Pastikan isi teks memiliki minimal satu baris cookie format Netscape (7 kolom dipisah tab)."""
    found = False
    for raw_line in content.splitlines():
        line = raw_line.rstrip("\r")
        if not line.strip():
            continue
        if line.startswith("#HttpOnly_"):
            line = line.removeprefix("#HttpOnly_")
        elif line.startswith("#"):
            continue
        parts = line.split("\t")
        if (
            len(parts) != 7
            or not parts[0].strip()
            or parts[1].upper() not in {"TRUE", "FALSE"}
            or parts[3].upper() not in {"TRUE", "FALSE"}
        ):
            return False
        found = True
    return found


def cookies_status() -> dict:
    """Kembalikan status keberadaan `cookies.txt` tanpa membocorkan isinya."""
    path = cookies_path()
    if path.is_file():
        st = path.stat()
        if st.st_size > 0:
            return {
                "present": True,
                "size_bytes": st.st_size,
                "updated_at": datetime.fromtimestamp(st.st_mtime, tz=UTC).isoformat(),
            }
    return {"present": False, "size_bytes": None, "updated_at": None}


def save_cookies(content: str) -> dict:
    """Validasi format Netscape `cookies.txt` lalu tulis secara atomik di folder kerja Klipin."""
    if not content.strip():
        raise ApiError(
            400,
            "VALIDATION_ERROR",
            "Isi file cookies.txt tidak boleh kosong.",
            {"content": "File cookies.txt kosong."},
        )
    raw = content.encode("utf-8")
    if len(raw) > COOKIES_MAX_BYTES:
        raise ApiError(
            400,
            "VALIDATION_ERROR",
            "Ukuran file cookies.txt terlalu besar (maksimal 5 MB).",
            {"content": "Ukuran file maksimal 5 MB."},
        )
    if not _is_valid_netscape_cookies(content):
        raise ApiError(
            400,
            "VALIDATION_ERROR",
            "Format file bukan Netscape cookies.txt. Ekspor cookies browser dalam format Netscape lalu unggah lagi.",
            {"content": "Format harus Netscape cookies.txt (7 kolom dipisah tab)."},
        )
    path = cookies_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".cookies.{os.getpid()}.tmp")
    with tmp.open("w", encoding="utf-8", newline="\n") as fh:
        fh.write(content)
    if os.name != "nt":
        os.chmod(tmp, 0o600)
    tmp.replace(path)
    log.info("cookies disimpan", size_bytes=len(raw))
    return cookies_status()


def delete_cookies() -> dict:
    """Hapus file `cookies.txt` dari folder kerja Klipin jika ada."""
    cookies_path().unlink(missing_ok=True)
    log.info("cookies dihapus")
    return cookies_status()
