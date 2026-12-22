"""Kontrol Job dari API: daftar, batal, coba ulang, konfirmasi (FR-022, FR-023)."""

from sqlalchemy import Connection, func, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from klipin import scripts, usage
from klipin.api.errors import ApiError
from klipin.db.models import Job, SourceStream, utcnow
from klipin.worker import pipeline

NEEDS_SOURCE_VIDEO = {"detect_layout", "transcribe", "score_highlights", "render"}
COPY_ON_RETRY = ("job_type", "source_stream_id", "clip_id", "upload_id", "script_id", "purpose",
                 "preview_at_ms", "scope_start_ms", "scope_end_ms", "is_heavy", "priority",
                 "checkpoint")
CANCELLED_MESSAGE = "Job dibatalkan."


def _get(session: Session, job_id: int) -> Job:
    job = session.get(Job, job_id)
    if job is None:
        raise ApiError(404, "NOT_FOUND", "Job tidak ditemukan.")
    return job


# Ada Job lebih baru untuk sasaran yang sama. Unggahan dicocokkan per platform karena percobaan ulangnya baris baru.
SUPERSEDED = """(EXISTS (SELECT 1 FROM jobs n WHERE n.id > jobs.id AND n.status <> 'cancelled'
  AND n.job_type = jobs.job_type AND n.job_type <> 'upload' AND n.purpose = jobs.purpose
  AND n.source_stream_id IS jobs.source_stream_id AND n.clip_id IS jobs.clip_id
  AND n.script_id IS jobs.script_id AND n.scope_start_ms IS jobs.scope_start_ms
  AND n.scope_end_ms IS jobs.scope_end_ms)
OR EXISTS (SELECT 1 FROM uploads u JOIN uploads n ON n.id > u.id AND n.platform = u.platform
  AND n.clip_id IS u.clip_id AND n.script_id IS u.script_id WHERE u.id = jobs.upload_id))"""


def superseded_ids(session: Session, ids: list[int]) -> set[int]:
    return set(session.scalars(select(Job.id).where(Job.id.in_(ids), text(SUPERSEDED))))


def list_jobs(session: Session, statuses: list[str] | None, stream_id: int | None,
              limit: int, offset: int, superseded: bool | None = None) -> tuple[list[Job], int]:
    query = select(Job)
    if statuses:
        query = query.where(Job.status.in_(statuses))
    if stream_id is not None:
        query = query.where(Job.source_stream_id == stream_id)
    if superseded is not None:
        query = query.where(text(SUPERSEDED if superseded else f"NOT {SUPERSEDED}"))
    total = session.scalar(select(func.count()).select_from(query.subquery()))
    items = session.scalars(query.order_by(Job.created_at.desc(), Job.id.desc())
                            .limit(limit).offset(offset)).all()
    return list(items), total


def get_job(session: Session, job_id: int) -> Job:
    return _get(session, job_id)


def _set_clip_status(conn: Connection, clip_id: int, frm: str, to: str) -> None:
    conn.execute(text("UPDATE clips SET status = :to, updated_at = :now "
                      "WHERE id = :id AND status = :frm"),
                 {"to": to, "frm": frm, "id": clip_id, "now": utcnow()})


def cancel_job(session: Session, job_id: int) -> Job:
    job = _get(session, job_id)
    if job.job_type == "record_live" and job.status == "running":
        cp = dict(job.checkpoint or {})
        if not cp.get("stop_requested"):
            job.checkpoint = {**cp, "stop_requested": True}
            job.updated_at = utcnow()
            session.commit()
            session.refresh(job)
        return job
    conn = session.connection()
    updated = conn.execute(text(
        "UPDATE jobs SET status = 'cancelled', updated_at = :now, finished_at = CASE "
        "WHEN status = 'queued' THEN :now ELSE finished_at END "
        "WHERE id = :id AND status IN ('queued', 'running')"),
        {"id": job_id, "now": utcnow()}).rowcount
    if not updated:
        raise ApiError(409, "INVALID_STATE", "Job sudah selesai dan tidak bisa dibatalkan.")
    if job.job_type == "render" and job.purpose == "final" and job.clip_id:
        _set_clip_status(conn, job.clip_id, "rendering", "approved")
    pipeline.on_failed(conn, job, CANCELLED_MESSAGE)
    session.commit()
    session.refresh(job)
    return job


def retry_job(session: Session, job_id: int) -> Job:
    job = _get(session, job_id)
    if job.status not in ("failed", "cancelled"):
        raise ApiError(409, "INVALID_STATE",
                       "Hanya Job yang gagal atau dibatalkan yang bisa dicoba lagi.")
    if job.job_type == "upload":  # Unggahan lama tetap `failed`; Unggahan baru lewat dialog (#91)
        raise ApiError(409, "INVALID_STATE", "Coba lagi dari dialog unggah Klip.")
    pending_retry = session.scalar(select(Job.id).where(
        Job.retry_of_job_id == job_id, Job.status.in_(("queued", "running"))))
    if pending_retry is not None:
        raise ApiError(409, "INVALID_STATE", "Job ini sudah sedang dicoba lagi.")
    if superseded_ids(session, [job_id]):  # mengulang unduhan lama akan memproses ulang stream yang sudah siap
        raise ApiError(409, "INVALID_STATE", "Job ini sudah digantikan Job yang lebih baru.")
    stream = session.get(SourceStream, job.source_stream_id) if job.source_stream_id else None
    if stream and stream.source_deleted_at and job.job_type in NEEDS_SOURCE_VIDEO:
        raise ApiError(409, "SOURCE_DELETED", "Video sumber sudah dihapus.")

    retry_cp = dict(job.checkpoint or {})
    if job.job_type == "record_live":
        retry_cp.pop("stop_requested", None)
    retry = Job(
        **{col: getattr(job, col) for col in COPY_ON_RETRY if col != "checkpoint"},
        checkpoint=retry_cp,
        retry_of_job_id=job.id,
    )
    session.add(retry)
    try:
        session.flush()
    except IntegrityError as exc:  # ux_jobs_script_active: naskah ini sudah punya Job lain
        session.rollback()
        raise ApiError(409, "INVALID_STATE", scripts.MSG_PRODUCING) from exc
    conn = session.connection()
    if stream is not None and job.scope_start_ms is None:
        if job.job_type == "download":
            pipeline.set_stream_status(conn, stream.id, "queued")
        elif job.job_type == "record_live":
            pipeline.set_stream_status(conn, stream.id, "recording")
        elif job.job_type in pipeline.PIPELINE_TYPES:
            pipeline.set_stream_status(conn, stream.id, "processing")
    if job.job_type == "render" and job.purpose == "final" and job.clip_id:
        _set_clip_status(conn, job.clip_id, "render_failed", "rendering")
    session.commit()
    session.refresh(retry)
    return retry


def confirm_job(session: Session, job_id: int, proceed: bool,
                range_ms: dict[str, int] | None) -> Job:
    """FR-022: lanjutkan Job `transcribe` yang ditahan, seluruhnya atau rentang tertentu."""
    job = _get(session, job_id)
    if job.job_type != "transcribe" or not job.awaiting_confirmation or job.status != "queued":
        raise ApiError(409, "INVALID_STATE", "Job ini tidak menunggu konfirmasi.")
    if not proceed:
        return job
    conn = session.connection()
    _, max_ms = usage.limits(conn)
    duration = session.scalar(select(SourceStream.duration_ms)
                              .where(SourceStream.id == job.source_stream_id)) or 0
    if range_ms is not None:
        start, end = range_ms["start_ms"], range_ms["end_ms"]
        if end <= start or (duration and end > duration):
            raise ApiError(400, "VALIDATION_ERROR", "Rentang waktu tidak valid.",
                           {"range": "Rentang harus di dalam durasi stream dan selesai setelah mulai."})
        if end - start > max_ms:
            msg = f"Rentang melebihi batas durasi per Job ({usage.format_duration(max_ms)})."
            raise ApiError(400, "VALIDATION_ERROR", msg, {"range": msg})
        job.checkpoint = {**(job.checkpoint or {}), "range": {"start_ms": start, "end_ms": end}}
    else:
        cp = job.checkpoint or {}
        effective_ms = usage.ranges_audio_ms(cp.get("ranges")) if "ranges" in cp else duration
        if effective_ms > max_ms:
            raise ApiError(409, "INVALID_STATE",
                           f"Durasi audio {usage.format_duration(effective_ms)} melebihi batas per Job "
                           f"({usage.format_duration(max_ms)}). Pilih rentang waktu tertentu atau "
                           "naikkan batas di Pengaturan.")
    job.awaiting_confirmation = 0
    session.commit()
    session.refresh(job)
    return job
