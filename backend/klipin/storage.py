"""Manajemen penyimpanan Stream Sumber & pembersihan berkas sementara (FR-024)."""

import shutil
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from klipin.api.errors import ApiError
from klipin.config import get_config
from klipin.db.models import Clip, Job, SourceStream, utcnow

log = structlog.get_logger(__name__)

TEMP_SUBDIRS_ON_READY = ("audio", "frames")
TEMP_SUBDIRS_ON_SOURCE_DELETE = ("audio", "frames", "segments", "cache", "render", "slices")
MSG_ACTIVE_JOB = "Tidak bisa menghapus saat ada Job yang sedang berjalan pada stream ini."
MSG_CONFIRM_REQUIRED = "Konfirmasi penghapusan diperlukan (?confirm=true)."


def stream_workdir(stream_id: int) -> Path:
    return get_config().klipin_home / "streams" / str(stream_id)


def file_size(path: str | Path | None) -> int:
    if not path:
        return 0
    try:
        p = Path(path)
        return p.stat().st_size if p.is_file() else 0
    except OSError:
        return 0


def dir_size(path: Path) -> int:
    if not path.is_dir():
        return 0
    total = 0
    for item in path.rglob("*"):
        try:
            if item.is_file() and not item.is_symlink():
                total += item.stat().st_size
        except OSError:
            continue
    return total


def _is_inside(child: Path, parent: Path) -> bool:
    try:
        child.resolve().relative_to(parent.resolve())
        return True
    except (OSError, ValueError):
        return False


def _should_unlink_source_video(stream: SourceStream) -> Path | None:
    """Kembalikan Path video sumber yang boleh dihapus dari disk.

    File lokal yang diimpor sebagai referensi eksternal (di luar KLIPIN_HOME) tidak pernah
    dihapus dari disk; hanya referensi di DB yang dilepas.
    """
    if not stream.video_path or stream.source_deleted_at is not None:
        return None
    video = Path(stream.video_path)
    if not video.is_file():
        return None
    if stream.source_type == "local_file" and not _is_inside(video, get_config().klipin_home):
        return None
    return video


def _has_active_job(session: Session, stream_id: int) -> bool:
    running = session.scalar(
        select(func.count())
        .select_from(Job)
        .where(
            Job.source_stream_id == stream_id,
            (Job.status == "running")
            | ((Job.job_type == "record_live") & (Job.status == "queued")),
        )
    )
    return bool(running)


def _get_stream(session: Session, stream_id: int) -> SourceStream:
    stream = session.get(SourceStream, stream_id)
    if stream is None:
        raise ApiError(404, "NOT_FOUND", "Stream Sumber tidak ditemukan.")
    return stream


def cleanup_stream_temp(stream_id: int) -> int:
    """Bersihkan folder audio chunk & frame sementara setelah Stream Sumber `ready` (FR-024)."""
    workdir = stream_workdir(stream_id)
    freed = 0
    for name in TEMP_SUBDIRS_ON_READY:
        sub = workdir / name
        if sub.is_dir():
            freed += dir_size(sub)
            shutil.rmtree(sub, ignore_errors=True)
    if freed:
        log.info("berkas sementara stream dibersihkan", stream_id=stream_id, bytes_freed=freed)
    return freed


def preview_delete_source_video(session: Session, stream_id: int) -> dict[str, Any]:
    """Pratinjau dampak hapus video sumber (jumlah Klip approved belum dirender & ruang dibebaskan)."""
    stream = _get_stream(session, stream_id)
    if _has_active_job(session, stream_id):
        raise ApiError(409, "INVALID_STATE", MSG_ACTIVE_JOB)

    unrendered_approved = int(
        session.scalar(
            select(func.count())
            .select_from(Clip)
            .where(
                Clip.source_stream_id == stream_id,
                Clip.status.in_(("approved", "render_failed")),
            )
        )
        or 0
    )

    bytes_to_free = 0
    video = _should_unlink_source_video(stream)
    if video is not None:
        bytes_to_free += file_size(video)
    workdir = stream_workdir(stream_id)
    for name in TEMP_SUBDIRS_ON_SOURCE_DELETE:
        bytes_to_free += dir_size(workdir / name)

    return {
        "unrendered_approved_clips": unrendered_approved,
        "bytes_to_free": bytes_to_free,
        "already_deleted": stream.source_deleted_at is not None,
    }


def delete_source_video(session: Session, stream_id: int) -> dict[str, Any]:
    """Hapus file video sumber & berkas sementara; Klip yang sudah dirender tetap aman (FR-024)."""
    stream = _get_stream(session, stream_id)
    if _has_active_job(session, stream_id):
        raise ApiError(409, "INVALID_STATE", MSG_ACTIVE_JOB)

    bytes_freed = 0
    video = _should_unlink_source_video(stream)
    if video is not None:
        size = file_size(video)
        try:
            video.unlink(missing_ok=True)
            bytes_freed += size
        except OSError as exc:
            log.warning("gagal menghapus file video sumber", path=str(video), error=str(exc))

    workdir = stream_workdir(stream_id)
    for name in TEMP_SUBDIRS_ON_SOURCE_DELETE:
        sub = workdir / name
        if sub.is_dir():
            bytes_freed += dir_size(sub)
            shutil.rmtree(sub, ignore_errors=True)

    now = utcnow()
    stream.video_path = None
    stream.source_deleted_at = stream.source_deleted_at or now
    stream.updated_at = now
    session.execute(
        text(
            "UPDATE transcription_chunks SET audio_path = NULL, updated_at = :now "
            "WHERE source_stream_id = :s AND audio_path IS NOT NULL"
        ),
        {"now": now, "s": stream_id},
    )
    session.commit()
    log.info("video sumber dihapus", stream_id=stream_id, bytes_freed=bytes_freed)
    return {"bytes_freed": bytes_freed}


def delete_stream(session: Session, stream_id: int, *, confirm: bool) -> dict[str, Any]:
    """Hapus Stream Sumber beserta data DB (CASCADE) dan folder kerja; output tidak dihapus."""
    if not confirm:
        raise ApiError(400, "VALIDATION_ERROR", MSG_CONFIRM_REQUIRED, {"confirm": MSG_CONFIRM_REQUIRED})

    stream = _get_stream(session, stream_id)
    if _has_active_job(session, stream_id):
        raise ApiError(409, "INVALID_STATE", MSG_ACTIVE_JOB)

    workdir = stream_workdir(stream_id)
    bytes_freed = dir_size(workdir)
    video = _should_unlink_source_video(stream)
    if video is not None and not _is_inside(video, workdir):
        size = file_size(video)
        try:
            video.unlink(missing_ok=True)
            bytes_freed += size
        except OSError as exc:
            log.warning("gagal menghapus file video sumber", path=str(video), error=str(exc))

    session.delete(stream)
    session.commit()

    if workdir.is_dir():
        shutil.rmtree(workdir, ignore_errors=True)

    log.info("stream dihapus", stream_id=stream_id, bytes_freed=bytes_freed)
    return {"bytes_freed": bytes_freed}
