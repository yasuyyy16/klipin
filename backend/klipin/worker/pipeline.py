"""Orkestrator pipeline: "Job X sukses → Job Y" (04-arsitektur.md §3.1) dan status Stream Sumber
(03-user-flow.md §4.1). Semua fungsi dipanggil di dalam transaksi pemanggil, sehingga Job
berikutnya dibuat atomik bersama penandaan status Job.
"""

import json
from typing import Any, Protocol

import structlog
from sqlalchemy import Connection, text

from klipin import app_settings, storage, usage
from klipin.db.models import utcnow

log = structlog.get_logger(__name__)

STREAM_TRANSITIONS = {
    "queued": {"downloading"},
    "downloading": {"processing", "failed"},
    "recording": {"processing", "failed"},
    "processing": {"ready", "failed"},
    "ready": {"processing"},
    "failed": {"queued", "processing", "recording"},
}
# Job yang menentukan status Stream Sumber (render/upload tidak).
PIPELINE_TYPES = {"download", "record_live", "transcribe", "detect_layout", "score_highlights"}


class JobInfo(Protocol):
    id: int
    job_type: str
    source_stream_id: int | None
    scope_start_ms: int | None
    clip_id: int | None
    purpose: str


def set_stream_status(conn: Connection, stream_id: int, new: str,
                      error: str | None = None) -> bool:
    """Ubah status Stream Sumber hanya jika transisinya sah menurut state machine."""
    current = conn.execute(text("SELECT status FROM source_streams WHERE id = :id"),
                           {"id": stream_id}).scalar()
    if current is None or new not in STREAM_TRANSITIONS.get(current, set()):
        if current != new:
            log.warning("transisi stream dilewati", stream_id=stream_id, dari=current, ke=new)
        return False
    conn.execute(text("UPDATE source_streams SET status = :st, error_message = :err, "
                      "updated_at = :now WHERE id = :id"),
                 {"st": new, "err": error, "now": utcnow(), "id": stream_id})
    return True


def create_job(conn: Connection, job_type: str, stream_id: int, **cols: Any) -> int:
    cols = {"job_type": job_type, "source_stream_id": stream_id, **cols}
    names = ", ".join(cols)
    marks = ", ".join(f":{k}" for k in cols)
    return conn.execute(text(f"INSERT INTO jobs ({names}) VALUES ({marks}) RETURNING id"),
                        cols).scalar()


def _is_stream_wide(job: JobInfo) -> bool:
    return job.job_type in PIPELINE_TYPES and job.scope_start_ms is None


def _transcribe_mode(conn: Connection) -> str:
    mode = app_settings.value(conn, "transcribe_mode", "candidates")
    return mode if mode in ("candidates", "full") else "candidates"


def _latest_succeeded(conn: Connection, stream_id: int, job_type: str) -> bool:
    row = conn.execute(text(
        "SELECT status, checkpoint FROM jobs WHERE source_stream_id = :s AND job_type = :t "
        "AND scope_start_ms IS NULL ORDER BY id DESC LIMIT 1"),
        {"s": stream_id, "t": job_type}).first()
    if row is None or row[0] != "succeeded":
        return False
    if job_type == "score_highlights" and row[1]:
        try:
            if json.loads(row[1]).get("phase") == "preselect":
                return False
        except ValueError:
            pass
    return True


def _checkpoint(conn: Connection, job_id: int) -> dict:
    raw = conn.execute(text("SELECT checkpoint FROM jobs WHERE id = :id"), {"id": job_id}).scalar()
    try:
        return json.loads(raw) if raw else {}
    except ValueError:
        return {}


def on_start(conn: Connection, job: JobInfo) -> None:
    if job.job_type == "download":
        set_stream_status(conn, job.source_stream_id, "downloading")
    elif job.job_type == "record_live" and job.source_stream_id is not None:
        set_stream_status(conn, job.source_stream_id, "recording")


def on_success(conn: Connection, job: JobInfo) -> None:
    if not _is_stream_wide(job):
        # Transcribe berrentang Penanda Live tidak memicu Job lain; blok analisis live (FR-013)
        # lanjut ke score_highlights blok yang sama. render/upload: T-046 & v1.1.
        if job.job_type == "transcribe" and _checkpoint(conn, job.id).get("live_block"):
            end_ms = conn.execute(text("SELECT scope_end_ms FROM jobs WHERE id = :id"),
                                  {"id": job.id}).scalar()
            create_job(conn, "score_highlights", job.source_stream_id,
                       scope_start_ms=job.scope_start_ms, scope_end_ms=end_ms, is_heavy=0,
                       checkpoint=json.dumps({"phase": "live_block"}))
        return
    stream = job.source_stream_id
    if job.job_type in ("download", "record_live"):
        set_stream_status(conn, stream, "processing")
        create_job(conn, "detect_layout", stream)
        if _transcribe_mode(conn) == "candidates":
            create_job(conn, "score_highlights", stream, checkpoint=json.dumps({"phase": "preselect"}))
        else:
            duration = conn.execute(text("SELECT duration_ms FROM source_streams WHERE id = :s"),
                                    {"s": stream}).scalar()
            create_job(conn, "transcribe", stream,
                       awaiting_confirmation=int(usage.needs_confirmation(conn, duration)))
    elif job.job_type == "score_highlights":
        cp = _checkpoint(conn, job.id)
        if cp.get("phase") == "preselect":
            ranges = cp.get("candidate_ranges") or []
            total_audio_ms = sum(max(0, int(e) - int(s)) for s, e in ranges)
            create_job(
                conn,
                "transcribe",
                stream,
                checkpoint=json.dumps({"ranges": ranges}),
                awaiting_confirmation=int(usage.needs_confirmation(conn, total_audio_ms)),
            )
            return
    elif job.job_type == "transcribe":
        create_job(conn, "score_highlights", stream, checkpoint=json.dumps({"phase": "finalize"}))
    if (
        job.job_type in ("detect_layout", "score_highlights")
        and all(_latest_succeeded(conn, stream, t) for t in ("detect_layout", "score_highlights"))
        and set_stream_status(conn, stream, "ready")
    ):
        storage.cleanup_stream_temp(stream)
        conn.execute(
            text(
                "UPDATE transcription_chunks SET audio_path = NULL, updated_at = :now "
                "WHERE source_stream_id = :s AND status = 'done' AND audio_path IS NOT NULL"
            ),
            {"now": utcnow(), "s": stream},
        )


def on_failed(conn: Connection, job: JobInfo, error: str | None) -> None:
    if _is_stream_wide(job) and job.source_stream_id is not None:
        set_stream_status(conn, job.source_stream_id, "failed", error)
    if (job.job_type == "render"
            and getattr(job, "purpose", "final") == "final"
            and getattr(job, "clip_id", None) is not None):
        conn.execute(text(
            "UPDATE clips SET status = 'render_failed', render_error = :err, "
            "updated_at = :now WHERE id = :cid AND status = 'rendering'"),
            {"err": error, "now": utcnow(), "cid": job.clip_id})
    if job.job_type == "upload" and getattr(job, "upload_id", None) is not None:
        conn.execute(text(
            "UPDATE uploads SET status = 'failed', error_message = COALESCE(:err, 'Unggahan gagal.'), "
            "resumable_session_url = NULL, updated_at = :now "
            "WHERE id = :uid AND status IN ('pending', 'uploading')"),
            {"err": error, "now": utcnow(), "uid": job.upload_id})
