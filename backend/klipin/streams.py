"""Stream Sumber dari URL: inspect, buat (mode `vod`/`live`), hentikan live, daftar, detail (FR-001, FR-003, FR-024)."""

import json
import os
import shutil
import stat
from concurrent.futures import ThreadPoolExecutor
from concurrent.futures import TimeoutError as FutureTimeout
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from klipin import fs, storage, usage
from klipin.api.errors import ApiError
from klipin.config import get_config
from klipin.db.models import Channel, Clip, Job, LayoutPreset, SourceStream, utcnow
from klipin.media import fake as fake_media
from klipin.media import probe, slices, ytdlp
from klipin.worker import pipeline

log = structlog.get_logger(__name__)

INSPECT_TIMEOUT_S = 10  # 06-api.md §4
DISK_FACTOR = 1.5  # FR-001: butuh ruang ≥ perkiraan ukuran × 1,5
CLIP_STATUSES = ("candidate", "approved", "rejected", "rendering", "rendered", "render_failed")
MSG_STILL_LIVE = "Stream ini masih live. Gunakan Rekam Live?"
MSG_NOT_LIVE = "Stream ini tidak sedang live. Gunakan Impor VOD."
MSG_DUPLICATE = "Video ini sudah pernah diimpor."
MSG_TIMEOUT = "yt-dlp tidak menjawab dalam 10 detik. Coba lagi."

# 06-api.md §4: maks. 1 inspect berjalan sekaligus; request berikutnya menunggu giliran.
_inspect_pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix="inspect")


def disk_free_bytes(path: Path) -> int:
    """Ruang kosong di drive folder kerja (folder terdekat yang sudah ada)."""
    while not path.exists() and path.parent != path:
        path = path.parent
    return shutil.disk_usage(path).free


def inspector():
    """yt-dlp asli, atau fixture saat `KLIPIN_PROVIDERS=fake` (tanpa jaringan)."""
    return fake_media.inspect if get_config().klipin_providers == "fake" else ytdlp.inspect


def run_inspect(url: str) -> ytdlp.InspectResult:
    """`ytdlp.inspect` dengan batas waktu & antrean satu-satu; error → `ApiError`."""
    try:
        ytdlp.platform_of(url)
        return _inspect_pool.submit(inspector(), url).result(timeout=INSPECT_TIMEOUT_S)
    except ytdlp.UrlNotSupportedError as e:
        raise ApiError(400, "URL_NOT_SUPPORTED", str(e)) from e
    except ytdlp.YtdlpError as e:
        raise ApiError(502, "UPSTREAM_ERROR", str(e)) from e
    except FutureTimeout as e:
        log.warning("inspect melewati batas waktu", url=url)
        raise ApiError(502, "UPSTREAM_ERROR", MSG_TIMEOUT) from e


def known_channel_id(session: Session, platform: str, external_id: str | None) -> int | None:
    if not external_id:
        return None
    return session.scalar(select(Channel.id).where(Channel.platform == platform,
                                                   Channel.external_id == external_id))


def _format_gb(n: int) -> str:
    return f"{n / 1e9:.1f}".replace(".", ",")


def check_disk(estimated_bytes: int | None, free_bytes: int) -> None:
    """FR-001: tolak bila ruang kosong < perkiraan × 1,5. Ukuran tak diketahui → lolos."""
    if estimated_bytes is None:
        return
    required = int(estimated_bytes * DISK_FACTOR)
    if free_bytes < required:
        raise ApiError(409, "INSUFFICIENT_DISK",
                       f"Butuh ±{_format_gb(required)} GB, tersedia {_format_gb(free_bytes)} GB. "
                       "Kosongkan ruang atau hapus video sumber lama.",
                       {"required_bytes": str(required), "free_bytes": str(free_bytes)})


def _find_or_create_channel(session: Session, info: ytdlp.InspectResult) -> int | None:
    if not info.channel_external_id:
        return None
    channel = session.scalar(select(Channel).where(
        Channel.platform == info.platform, Channel.external_id == info.channel_external_id))
    name = (info.channel_name or info.channel_external_id)[:200]
    if channel is None:
        channel = Channel(platform=info.platform, external_id=info.channel_external_id, name=name)
        session.add(channel)
        session.flush()
    elif channel.name != name:
        channel.name = name
    return channel.id


def _next_id(session: Session) -> int:
    """Id yang belum pernah punya folder kerja. SQLite memakai ulang id stream yang dihapus, dan
    isi folder yang tertinggal akan dikira milik stream baru (yt-dlp melewati berkas yang ada)."""
    root = get_config().klipin_home / "streams"
    used = [int(d.name) for d in root.iterdir() if d.name.isdecimal()] if root.is_dir() else []
    return max([session.scalar(select(func.max(SourceStream.id))) or 0, *used]) + 1


def _create_url_stream(
    session: Session,
    url: str,
    info: ytdlp.InspectResult,
    *,
    source_type: str,
    status: str,
    job_type: str,
    duration_ms: int | None,
    live_analysis_enabled: bool = False,
    live_started_at: str | None = None,
    light_mode: bool = False,
) -> tuple[SourceStream, Job]:
    existing = session.scalar(select(SourceStream.id).where(
        SourceStream.platform == info.platform,
        SourceStream.external_video_id == info.external_video_id,
        SourceStream.status != "failed"))
    if existing is not None:
        raise ApiError(409, "INVALID_STATE", MSG_DUPLICATE,
                       {"existing_stream_id": str(existing)})
    expected_bytes = info.estimated_audio_bytes if light_mode else info.estimated_size_bytes
    check_disk(expected_bytes, disk_free_bytes(get_config().klipin_home))

    stream = SourceStream(
        id=_next_id(session),
        channel_id=_find_or_create_channel(session, info),
        source_type=source_type,
        platform=info.platform,
        source_url=info.webpage_url or url.strip(),
        external_video_id=info.external_video_id,
        title=info.title,
        duration_ms=duration_ms,
        status=status,
        live_analysis_enabled=int(bool(live_analysis_enabled)),
        live_started_at=live_started_at,
    )
    session.add(stream)
    session.flush()
    extra_cols = {"checkpoint": json.dumps({"light_mode": True})} if light_mode else {}
    job_id = pipeline.create_job(session.connection(), job_type, stream.id, **extra_cols)
    session.commit()
    log.info("stream dibuat", stream_id=stream.id, job_id=job_id, platform=info.platform,
             source_type=source_type, light_mode=light_mode)
    return stream, session.get(Job, job_id)


def create_vod(session: Session, url: str, *, light_mode: bool = False) -> tuple[SourceStream, Job]:
    """Buat Stream Sumber `vod_url` (`queued`) + Job `download` dalam satu transaksi."""
    info = run_inspect(url)
    if info.is_live:
        raise ApiError(409, "INVALID_STATE", MSG_STILL_LIVE)
    return _create_url_stream(
        session, url, info, source_type="vod_url", status="queued",
        job_type="download", duration_ms=info.duration_ms, light_mode=light_mode,
    )


def create_live(
    session: Session,
    url: str,
    live_analysis_enabled: bool = False,
) -> tuple[SourceStream, Job]:
    """Buat Stream Sumber `live_url` (`recording`) + Job `record_live` dalam satu transaksi."""
    info = run_inspect(url)
    if not info.is_live:
        raise ApiError(409, "INVALID_STATE", MSG_NOT_LIVE)
    return _create_url_stream(
        session, url, info, source_type="live_url", status="recording",
        job_type="record_live", duration_ms=0,
        live_analysis_enabled=live_analysis_enabled, live_started_at=utcnow(),
    )


def create_local(
    session: Session,
    raw_path: str,
    *,
    channel_id: int | None = None,
    copy_to_workdir: bool = False,
) -> tuple[SourceStream, Job, Job]:
    """Impor file video lokal (FR-002): validasi FFprobe, opsional salin, jadwalkan pipeline."""
    if channel_id is not None and session.get(Channel, channel_id) is None:
        raise ApiError(400, "VALIDATION_ERROR", "Kanal tidak ditemukan.",
                       {"channel_id": "Kanal tidak ditemukan."})

    src = Path(os.path.abspath(raw_path.strip()))
    try:
        st = os.lstat(src)
    except FileNotFoundError as exc:
        raise ApiError(400, "VALIDATION_ERROR", "File tidak ditemukan.",
                       {"path": "File tidak ditemukan."}) from exc
    except OSError as exc:
        raise ApiError(400, "VALIDATION_ERROR", "Path file tidak valid.",
                       {"path": "Path file tidak valid."}) from exc

    if stat.S_ISLNK(st.st_mode):
        raise ApiError(400, "VALIDATION_ERROR", "Symlink tidak didukung.",
                       {"path": "Symlink tidak didukung."})
    if not stat.S_ISREG(st.st_mode):
        raise ApiError(400, "VALIDATION_ERROR", "Path bukan file video.",
                       {"path": "Path bukan file video."})
    if src.suffix.lower() not in fs.VIDEO_EXTENSIONS:
        msg = "Format tidak didukung. Gunakan file mp4, mkv, mov, atau webm."
        raise ApiError(400, "VALIDATION_ERROR", msg, {"path": msg})
    if st.st_size <= 0:
        msg = "File video kosong atau tidak valid."
        raise ApiError(400, "VALIDATION_ERROR", msg, {"path": msg})
    if st.st_size > fs.MAX_LOCAL_FILE_BYTES:
        msg = "Ukuran file melebihi batas 20 GB."
        raise ApiError(400, "VALIDATION_ERROR", msg, {"path": msg})

    try:
        info = probe.probe_video(src)
    except ValueError as exc:
        msg = "Format tidak didukung atau file video rusak."
        raise ApiError(400, "VALIDATION_ERROR", msg, {"path": msg}) from exc

    if not info.has_video:
        msg = "Format tidak didukung atau file tidak memiliki trek video."
        raise ApiError(400, "VALIDATION_ERROR", msg, {"path": msg})
    if not info.has_audio:
        msg = "Video tidak memiliki audio, transkripsi tidak bisa dilakukan."
        raise ApiError(400, "VALIDATION_ERROR", msg, {"path": msg})
    if info.duration_ms is None or info.duration_ms <= 0:
        msg = "Durasi video tidak terbaca."
        raise ApiError(400, "VALIDATION_ERROR", msg, {"path": msg})

    if copy_to_workdir:
        required = int(st.st_size * 1.1)
        free = disk_free_bytes(get_config().klipin_home)
        if free < required:
            raise ApiError(
                409,
                "INSUFFICIENT_DISK",
                "Ruang disk tidak cukup untuk menyalin file video ke folder kerja.",
                {"required_bytes": str(required), "free_bytes": str(free)},
            )

    stream = SourceStream(
        id=_next_id(session),
        channel_id=channel_id,
        source_type="local_file",
        platform="local",
        source_url=None,
        external_video_id=None,
        title=(src.stem or src.name)[:200],
        duration_ms=info.duration_ms,
        status="processing",
        has_chat=0,
        video_width=info.width,
        video_height=info.height,
        video_fps=info.fps,
    )
    session.add(stream)
    session.flush()

    if copy_to_workdir:
        dest_dir = get_config().klipin_home / "streams" / str(stream.id)
        dest_dir.mkdir(parents=True, exist_ok=True)
        dest = dest_dir / f"source{src.suffix.lower()}"
        tmp_dest = dest_dir / f".source.tmp{src.suffix.lower()}"
        try:
            shutil.copy2(src, tmp_dest)
            tmp_dest.replace(dest)
        except OSError as exc:
            tmp_dest.unlink(missing_ok=True)
            session.rollback()
            raise ApiError(500, "INTERNAL_ERROR", "Gagal menyalin file ke folder kerja.") from exc
        stream.video_path = str(dest)
    else:
        stream.video_path = str(src)

    conn = session.connection()
    detect_id = pipeline.create_job(conn, "detect_layout", stream.id)
    if pipeline._transcribe_mode(conn) == "candidates":
        second_id = pipeline.create_job(
            conn,
            "score_highlights",
            stream.id,
            checkpoint=json.dumps({"phase": "preselect"}),
        )
    else:
        second_id = pipeline.create_job(
            conn,
            "transcribe",
            stream.id,
            awaiting_confirmation=int(usage.needs_confirmation(conn, info.duration_ms)),
        )
    session.commit()
    log.info(
        "stream lokal dibuat",
        stream_id=stream.id,
        detect_job_id=detect_id,
        second_job_id=second_id,
        copy_to_workdir=copy_to_workdir,
    )
    return stream, session.get(Job, detect_id), session.get(Job, second_id)


def stop_live(session: Session, stream_id: int) -> tuple[SourceStream, bool]:
    """Hentikan rekaman live dengan aman (idempoten bila sudah tidak `recording`)."""
    stream = get_stream(session, stream_id)
    if stream.status != "recording":
        return stream, False
    job = session.scalar(select(Job).where(
        Job.source_stream_id == stream.id,
        Job.job_type == "record_live",
        Job.status.in_(("queued", "running")),
    ).order_by(Job.id.desc()))
    if job is not None:
        cp = dict(job.checkpoint or {})
        if not cp.get("stop_requested"):
            job.checkpoint = {**cp, "stop_requested": True}
            job.updated_at = utcnow()
            session.commit()
    return stream, True


def get_stream(session: Session, stream_id: int) -> SourceStream:
    stream = session.get(SourceStream, stream_id)
    if stream is None:
        raise ApiError(404, "NOT_FOUND", "Stream Sumber tidak ditemukan.")
    return stream


def list_streams(session: Session, statuses: list[str] | None, limit: int,
                 offset: int) -> tuple[list[SourceStream], int]:
    query = select(SourceStream)
    if statuses:
        query = query.where(SourceStream.status.in_(statuses))
    total = session.scalar(select(func.count()).select_from(query.subquery()))
    items = session.scalars(query.order_by(SourceStream.created_at.desc(),
                                           SourceStream.id.desc()).limit(limit).offset(offset))
    return list(items), total


def _file_size(path: str | None) -> int:
    try:
        return Path(path).stat().st_size if path else 0
    except OSError:
        return 0


def summaries(session: Session, streams: list[SourceStream]) -> list[dict[str, Any]]:
    """Data ringkas per Stream Sumber untuk P-02: Kanal, jumlah Klip per status, ukuran file."""
    ids = [s.id for s in streams]
    channel_ids = {s.channel_id for s in streams if s.channel_id}
    channels = dict(session.execute(select(Channel.id, Channel.name)
                                    .where(Channel.id.in_(channel_ids))).all())
    counts: dict[int, dict[str, int]] = {i: dict.fromkeys(CLIP_STATUSES, 0) for i in ids}
    rendered: dict[int, int] = dict.fromkeys(ids, 0)
    for sid, status, n in session.execute(
            select(Clip.source_stream_id, Clip.status, func.count())
            .where(Clip.source_stream_id.in_(ids)).group_by(Clip.source_stream_id, Clip.status)):
        counts[sid][status] = n
    for sid, video, srt in session.execute(
            select(Clip.source_stream_id, Clip.output_video_path, Clip.output_srt_path)
            .where(Clip.source_stream_id.in_(ids), Clip.output_video_path.is_not(None))):
        rendered[sid] += _file_size(video) + _file_size(srt)
    return [{
        "id": s.id, "title": s.title, "platform": s.platform, "source_type": s.source_type,
        "status": s.status, "duration_ms": s.duration_ms, "error_message": s.error_message,
        "created_at": s.created_at, "channel_id": s.channel_id,
        "channel": {"id": s.channel_id, "name": channels[s.channel_id]}
        if s.channel_id in channels else None,
        "storage": {
            "source_bytes": 0
            if s.source_deleted_at
            else (
                _file_size(s.video_path)
                + storage.dir_size(storage.stream_workdir(s.id) / "segments")
                + storage.dir_size(storage.stream_workdir(s.id) / "slices")
            ),
            "rendered_bytes": rendered[s.id],
            "source_deleted": s.source_deleted_at is not None,
        },
        "clip_counts": counts[s.id],
    } for s in streams]


def _llm_failures(session: Session, stream: SourceStream) -> dict[str, Any] | None:
    """Jendela terpilih yang belum berhasil dinilai LLM, beserta sebab dari Job skor terakhir."""
    if stream.status != "ready":
        return None
    total, done = session.execute(text(
        "SELECT count(*), coalesce(sum(llm_status = 'done'), 0) FROM highlight_windows "
        "WHERE source_stream_id = :s AND preselected = 1"), {"s": stream.id}).one()
    if total == done:
        return None
    checkpoint = session.scalar(select(Job.checkpoint).where(
        Job.source_stream_id == stream.id, Job.job_type == "score_highlights",
        Job.scope_start_ms.is_(None), Job.status == "succeeded").order_by(Job.id.desc()).limit(1))
    return {"failed": total - done, "total": total, "reason": (checkpoint or {}).get("llm_error")}


def detail(session: Session, stream: SourceStream) -> dict[str, Any]:
    data = summaries(session, [stream])[0]
    preset = (session.get(LayoutPreset, stream.suggested_layout_preset_id)
              if stream.suggested_layout_preset_id else None)
    active = session.scalars(select(Job).where(
        Job.source_stream_id == stream.id, Job.status.in_(("queued", "running")))
        .order_by(Job.created_at, Job.id))
    return {
        **data,
        "source_url": stream.source_url,
        "detected_language": stream.detected_language,
        "has_chat": bool(stream.has_chat),
        "audio_only": slices.is_audio_only_source(stream.video_path),
        "suggested_layout_preset": {"id": preset.id, "code": preset.code} if preset else None,
        "active_jobs": [{"id": j.id, "job_type": j.job_type, "status": j.status,
                         "progress_pct": j.progress_pct, "stage": j.stage,
                         "awaiting_confirmation": bool(j.awaiting_confirmation)}
                        for j in active],
        "llm_failures": _llm_failures(session, stream),
    }


def inspect_response(session: Session, url: str) -> dict[str, Any]:
    info = run_inspect(url)
    return {
        "platform": info.platform,
        "external_video_id": info.external_video_id,
        "title": info.title,
        "channel": {"external_id": info.channel_external_id, "name": info.channel_name,
                    "known_channel_id": known_channel_id(session, info.platform,
                                                         info.channel_external_id)},
        "duration_ms": info.duration_ms,
        "is_live": info.is_live,
        "has_chat_replay": info.has_chat_replay,
        "estimated_size_bytes": info.estimated_size_bytes,
        "disk_free_bytes": disk_free_bytes(get_config().klipin_home),
    }



def rescore(session: Session, stream_id: int) -> Job:
    """FR-012: Job `score_highlights` dengan bobot terbaru, memakai cache `highlight_windows`."""
    stream = get_stream(session, stream_id)
    if stream.status != "ready":
        raise ApiError(409, "INVALID_STATE",
                       "Hitung ulang skor hanya bisa setelah stream selesai diproses.")
    conn = session.connection()
    pipeline.set_stream_status(conn, stream_id, "processing")
    job_id = pipeline.create_job(conn, "score_highlights", stream_id)
    session.commit()
    return session.get(Job, job_id)
