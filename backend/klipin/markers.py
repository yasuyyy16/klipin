"""Logika Penanda Live: pembuatan penanda rentang, penutupan Tandai Mulai/Selesai, dan daftar (FR-004)."""

import re
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from klipin import app_settings, clips
from klipin.api.errors import ApiError
from klipin.api.schemas.jobs import JobResponse
from klipin.db.models import Clip, Job, LiveMarker, SourceStream, utcnow
from klipin.worker.handlers.download import stream_dir

MIN_MARKER_SECONDS = 15
MAX_MARKER_SECONDS = 180
SEGMENT_FILE_RE = re.compile(r"^[0-9]{6}\.ts$")
MSG_NOT_RECORDING = "Stream tidak sedang merekam live."
MSG_NO_RECORDED_SEGMENTS = "Belum ada segmen live yang terekam."
MSG_OPEN_START_END = "Masih ada penanda Tandai Mulai yang belum diakhiri."
MSG_MARKER_NOT_FOUND = "Penanda Live tidak ditemukan."
MSG_MARKER_ALREADY_ENDED = "Penanda Live ini sudah selesai."
MSG_NO_PROGRESS_SINCE_START = "Belum ada segmen live baru sejak Tandai Mulai."
MSG_DURATION_WARNING = "Durasi melebihi 3 menit"


def current_recorded_ms(session: Session, stream: SourceStream) -> int:
    """Posisi rekaman live saat ini (ms) dari stream, checkpoint worker, dan segmen .ts."""
    best = int(stream.duration_ms or 0)
    latest_live_job = session.scalar(
        select(Job)
        .where(Job.source_stream_id == stream.id, Job.job_type == "record_live")
        .order_by(Job.id.desc())
        .limit(1)
    )
    if latest_live_job and isinstance(latest_live_job.checkpoint, dict):
        best = max(best, int(latest_live_job.checkpoint.get("recorded_ms") or 0))
    seg_dir = stream_dir(stream.id) / "segments"
    if seg_dir.is_dir():
        count = sum(1 for entry in seg_dir.iterdir()
                    if entry.is_file() and SEGMENT_FILE_RE.match(entry.name))
        if count > 0:
            seg_s = int(app_settings.value(session.connection(), "live_segment_seconds", 10) or 10)
            best = max(best, count * seg_s * 1000)
    return max(0, best)


def _marker_dict(marker: LiveMarker) -> dict[str, Any]:
    return {
        "id": marker.id,
        "source_stream_id": marker.source_stream_id,
        "kind": marker.kind,
        "start_ms": marker.start_ms,
        "end_ms": marker.end_ms,
        "created_at": marker.created_at,
    }


def _create_clip_and_transcribe_job(
    session: Session,
    stream: SourceStream,
    marker: LiveMarker,
    start_ms: int,
    end_ms: int,
) -> tuple[Clip, Job]:
    preset_id, style_id, name = clips.defaults(session.connection(), stream.id)
    now = utcnow()
    clip = Clip(
        source_stream_id=stream.id,
        origin="live_marker",
        live_marker_id=marker.id,
        status="candidate",
        start_ms=start_ms,
        end_ms=end_ms,
        layout_preset_id=preset_id,
        subtitle_style_id=style_id,
        title=f"{name} - {clips.clock(start_ms)}"[:100],
        created_at=now,
        updated_at=now,
    )
    session.add(clip)
    session.flush()

    job = Job(
        job_type="transcribe",
        status="queued",
        source_stream_id=stream.id,
        purpose="final",
        scope_start_ms=start_ms,
        scope_end_ms=end_ms,
        is_heavy=0,
        created_at=now,
        updated_at=now,
    )
    session.add(job)
    return clip, job


def create_marker(
    session: Session,
    stream_id: int,
    *,
    kind: str,
    seconds: int | None = None,
) -> dict[str, Any]:
    """Buat Penanda Live pada stream yang sedang merekam (FR-004)."""
    stream = clips.get_stream(session, stream_id)
    if stream.status != "recording":
        raise ApiError(409, "INVALID_STATE", MSG_NOT_RECORDING)

    now_ms = current_recorded_ms(session, stream)
    if kind == "start_end":
        open_marker = session.scalar(
            select(LiveMarker)
            .where(
                LiveMarker.source_stream_id == stream.id,
                LiveMarker.kind == "start_end",
                LiveMarker.end_ms.is_(None),
            )
            .limit(1)
        )
        if open_marker is not None:
            raise ApiError(409, "INVALID_STATE", MSG_OPEN_START_END)
        marker = LiveMarker(
            source_stream_id=stream.id,
            kind="start_end",
            start_ms=now_ms,
            end_ms=None,
            created_at=utcnow(),
        )
        session.add(marker)
        session.commit()
        session.refresh(marker)
        return {
            "marker": _marker_dict(marker),
            "clip": None,
            "job": None,
            "info": None,
        }

    sec = seconds if seconds is not None else int(
        app_settings.value(session.connection(), "live_last_n_default_s", 60) or 60
    )
    if not MIN_MARKER_SECONDS <= sec <= MAX_MARKER_SECONDS:
        msg = "Pilih durasi antara 15 dan 180 detik."
        raise ApiError(400, "VALIDATION_ERROR", msg, {"seconds": msg})
    if now_ms <= 0:
        raise ApiError(409, "INVALID_STATE", MSG_NO_RECORDED_SEGMENTS)

    window_ms = sec * 1000
    if now_ms < window_ms:
        start_ms = 0
        end_ms = now_ms
        info: str | None = f"Rekaman baru {now_ms // 1000} detik"
    else:
        start_ms = now_ms - window_ms
        end_ms = now_ms
        info = None

    marker = LiveMarker(
        source_stream_id=stream.id,
        kind="last_n_seconds",
        start_ms=start_ms,
        end_ms=end_ms,
        created_at=utcnow(),
    )
    session.add(marker)
    session.flush()
    clip, job = _create_clip_and_transcribe_job(session, stream, marker, start_ms, end_ms)
    session.commit()
    session.refresh(marker)
    session.refresh(clip)
    session.refresh(job)
    return {
        "marker": _marker_dict(marker),
        "clip": clips.summary(clip, [], session.connection()),
        "job": JobResponse.model_validate(job).model_dump(mode="json"),
        "info": info,
    }


def finish_marker(session: Session, marker_id: int, *, end: bool) -> dict[str, Any]:
    """Tutup penanda `start_end` di posisi rekaman live sekarang lalu buat Klip & Job."""
    if not end:
        msg = "Field end harus bernilai true."
        raise ApiError(400, "VALIDATION_ERROR", msg, {"end": msg})

    marker = session.get(LiveMarker, marker_id)
    if marker is None:
        raise ApiError(404, "NOT_FOUND", MSG_MARKER_NOT_FOUND)
    if marker.kind != "start_end" or marker.end_ms is not None:
        raise ApiError(409, "INVALID_STATE", MSG_MARKER_ALREADY_ENDED)

    stream = clips.get_stream(session, marker.source_stream_id)
    now_ms = current_recorded_ms(session, stream)
    if now_ms <= marker.start_ms:
        raise ApiError(409, "INVALID_STATE", MSG_NO_PROGRESS_SINCE_START)

    marker.end_ms = now_ms
    session.flush()
    clip, job = _create_clip_and_transcribe_job(session, stream, marker, marker.start_ms, now_ms)
    session.commit()
    session.refresh(marker)
    session.refresh(clip)
    session.refresh(job)

    too_long = (now_ms - marker.start_ms) > clips.MAX_RESULT_MS
    warning = MSG_DURATION_WARNING if too_long else None
    return {
        "marker": _marker_dict(marker),
        "clip": clips.summary(clip, [], session.connection()),
        "job": JobResponse.model_validate(job).model_dump(mode="json"),
        "info": None,
        "warning": warning,
    }


def list_markers(session: Session, stream_id: int) -> list[dict[str, Any]]:
    """Daftar Penanda Live untuk Stream Sumber tertentu beserta info Klip terkait."""
    clips.get_stream(session, stream_id)
    rows = session.execute(
        select(LiveMarker, Clip.id, Clip.status)
        .outerjoin(Clip, Clip.live_marker_id == LiveMarker.id)
        .where(LiveMarker.source_stream_id == stream_id)
        .order_by(LiveMarker.start_ms.asc(), LiveMarker.id.asc())
    ).all()
    return [
        {
            **_marker_dict(marker),
            "clip_id": clip_id,
            "clip_status": clip_status,
        }
        for marker, clip_id, clip_status in rows
    ]
