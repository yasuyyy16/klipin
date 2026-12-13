"""Klip: daftar, detail, transisi review, edit, Klip manual, jepret, data timeline (FR-014, FR-015).

Transisi status mengikuti 03-user-flow.md §4.3; transisi ke status yang sudah berlaku = 200
tanpa perubahan (06-api.md). Edit Klip `rendered`/`render_failed` → `approved` (perlu render
ulang); Klip `rendering` terkunci.
"""

import hashlib
import json
import os
import threading
from pathlib import Path
from typing import Any

import cv2
from sqlalchemy import Connection, func, select, text
from sqlalchemy.orm import Session

from klipin import app_settings, assets, cuts, layouts, render_manifest
from klipin import texts as clip_texts
from klipin.api.errors import ApiError
from klipin.config import get_config
from klipin.db.models import Clip, Job, LayoutPreset, SourceStream, SubtitleStyle, Upload, utcnow
from klipin.layout import crop_path, frame_crop
from klipin.layout.face_detect import FaceDetector
from klipin.media import slices

# BR-004: hasil 15 dtk–3 menit; rentang video sumber (potongan pertama s.d. terakhir) ≤ 10 menit
MIN_MS, MAX_RESULT_MS, MAX_SPAN_MS = 15_000, 180_000, 600_000
# analisis wajah pratinjau berjalan di dalam request (±1/3 durasi video), jadi dibatasi
CROP_PREVIEW_MAX_MS = 180_000
PREVIEW_DURATION_MS = 5_000
CLIP_STATUSES = {"candidate", "approved", "rejected", "rendering", "rendered", "render_failed"}
MSG_DURATION = "Durasi klip harus 15 detik–3 menit, dengan bahan video sumber maksimal 10 menit."
MSG_LOCKED = "Klip sedang dirender. Tunggu sampai selesai."
MSG_APPROVE_FIRST = "Setujui klip dulu sebelum render."
MSG_SOURCE_DELETED = "Video sumber sudah dihapus."
MSG_UPLOADING = "Klip sedang diunggah. Tunggu selesai atau batalkan dulu."
# aksi → (status asal yang sah, status tujuan)
TRANSITIONS = {
    "approve": ({"candidate"}, "approved"),
    "reject": ({"candidate", "approved"}, "rejected"),
    "restore": ({"rejected"}, "candidate"),
    "unapprove": ({"approved"}, "candidate"),
}
ACTION_LABEL = {"approve": "disetujui", "reject": "ditolak", "restore": "dipulihkan",
                "unapprove": "dibatalkan persetujuannya"}
TRANSCRIPT_MAX_MS = 30 * 60_000
SNAP_MS = 2_000


def get_clip(session: Session, clip_id: int) -> Clip:
    clip = session.get(Clip, clip_id)
    if clip is None:
        raise ApiError(404, "NOT_FOUND", "Klip tidak ditemukan.")
    return clip


def get_stream(session: Session, stream_id: int) -> SourceStream:
    stream = session.get(SourceStream, stream_id)
    if stream is None:
        raise ApiError(404, "NOT_FOUND", "Stream Sumber tidak ditemukan.")
    return stream


def _uploads(session: Session, clip_ids: list[int]) -> dict[int, list[dict]]:
    out: dict[int, list[dict]] = {i: [] for i in clip_ids}
    if clip_ids:
        for cid, platform, mode, status in session.execute(text(
                "SELECT clip_id, platform, mode, status FROM uploads WHERE clip_id IN ("
                + ",".join(map(str, clip_ids)) + ") ORDER BY id")):
            out[cid].append({"platform": platform, "mode": mode, "status": status})
    return out


def parts_of(c: Clip) -> list[cuts.Part]:
    return cuts.of(c.start_ms, c.end_ms, c.segments)


def effective_ms(c: Clip) -> int:
    """Durasi hasil: rentang luar dikurangi bagian yang dibuang di editor."""
    return c.end_ms - c.start_ms - (c.cut_ms or 0)


def _duration_ok(parts: list[cuts.Part]) -> bool:
    """BR-004: hasil 15 detik–3 menit, rentang sumber maksimal 10 menit."""
    return (MIN_MS <= cuts.total_ms(parts) <= MAX_RESULT_MS
            and cuts.bounds(parts)[1] - cuts.bounds(parts)[0] <= MAX_SPAN_MS)


def _apply_parts(c: Clip, parts: list[cuts.Part]) -> None:
    """Keempat kolom harus berubah bersamaan karena dijaga satu CHECK."""
    c.start_ms, c.end_ms = cuts.bounds(parts)
    c.segments = cuts.stored(parts)
    c.cut_ms = c.end_ms - c.start_ms - cuts.total_ms(parts)


def untranscribed_ms(conn: Connection, stream_id: int, parts: list[cuts.Part]) -> int:
    """Lama bagian terpakai yang belum ditranskripsi (subtitle di sana kosong). < 1 dtk = 0."""
    done = conn.execute(text(
        "SELECT start_ms, end_ms FROM transcription_chunks WHERE source_stream_id = :s "
        "AND status = 'done' ORDER BY start_ms"), {"s": stream_id}).all()
    missing = 0
    for first, last in parts:
        cursor = first
        for a, b in done:
            if b <= cursor or a >= last:
                continue
            missing += max(0, a - cursor)
            cursor = b
        missing += max(0, last - cursor)
    return missing if missing >= 1_000 else 0


def summary(c: Clip, uploads: list[dict], conn: Connection | None = None) -> dict[str, Any]:
    return {"id": c.id, "source_stream_id": c.source_stream_id, "origin": c.origin,
            "status": c.status, "start_ms": c.start_ms, "end_ms": c.end_ms,
            "duration_ms": effective_ms(c), "score": c.score,
            "score_partial": bool(c.score_partial), "category": c.category, "reason": c.reason,
            "title": c.title, "layout_preset_id": c.layout_preset_id,
            "aspect_ratio": c.aspect_ratio, "frame_crop": c.frame_crop,
            "needs_rerender": needs_rerender(c, conn), "uploads": uploads}


def needs_rerender(c: Clip, conn: Connection | None = None) -> bool:
    return render_manifest.is_rerender_needed(conn, c)


def list_clips(session: Session, stream_id: int, statuses: list[str] | None, sort: str,
               limit: int, offset: int) -> tuple[list[dict], int]:
    get_stream(session, stream_id)
    query = select(Clip).where(Clip.source_stream_id == stream_id)
    query = (query.where(Clip.status.in_(statuses)) if statuses
             else query.where(Clip.status != "rejected"))  # default: semua kecuali ditolak
    total = session.scalar(select(func.count()).select_from(query.subquery()))
    order = ((Clip.start_ms, Clip.id) if sort == "start"
             else (Clip.score.desc().nulls_last(), Clip.start_ms, Clip.id))
    items = list(session.scalars(query.order_by(*order).limit(limit).offset(offset)))
    uploads = _uploads(session, [c.id for c in items])
    conn = session.connection()
    return [summary(c, uploads[c.id], conn) for c in items], total


def detail(session: Session, c: Clip) -> dict[str, Any]:
    stream = session.get(SourceStream, c.source_stream_id)
    preset = session.get(LayoutPreset, c.layout_preset_id)
    conn = session.connection()
    source, regions = layouts.effective_regions(conn, c.id)
    language = stream.detected_language
    languages = ["source"] + (["id"] if language and language != "id" else [])
    output = None
    if c.output_video_path:
        output = {"video_url": f"/api/v1/media/clips/{c.id}/video",
                  "srt_url": f"/api/v1/media/clips/{c.id}/srt", "rendered_at": c.rendered_at}
    from klipin.publishing import manual

    channel_name = manual._channel_name(session, c.source_stream_id)
    return {
        **summary(c, _uploads(session, [c.id])[c.id], conn),
        "score_breakdown": {"audio": c.score_audio, "chat": c.score_chat, "llm": c.score_llm,
                            "partial": bool(c.score_partial)},
        "layout_preset": {"id": preset.id, "code": preset.code, "params": preset.params or {}},
        "regions": {"source": source, "items": regions},
        "layers": assets.layers_payload(conn, c.id),
        "texts": clip_texts.clip_texts(conn, c.id),
        "segments": [{"start_ms": p[0], "end_ms": p[1], "speed": cuts.speed_of(p),
                      "transition": cuts.transition_of(p)} for p in parts_of(c)],
        "untranscribed_ms": untranscribed_ms(conn, c.source_stream_id, parts_of(c)),
        "source_volume_pct": c.source_volume_pct,
        "subtitle_style_id": c.subtitle_style_id, "subtitle_language": c.subtitle_language,
        "available_languages": languages, "detected_language": language,
        "subtitle_overrides": c.subtitle_overrides, "translated_lines": c.translated_lines,
        "caption_drafts": manual.effective_drafts(c, channel_name),
        "caption_templates": app_settings.get(session, "caption_templates"),
        "render_error": c.render_error, "render_manifest": c.render_manifest, "output": output,
    }


def _duration_error() -> ApiError:
    return ApiError(400, "VALIDATION_ERROR", MSG_DURATION, {"duration_ms": MSG_DURATION})


def transition(session: Session, clip_id: int, action: str) -> Clip:
    clip = get_clip(session, clip_id)
    sources, target = TRANSITIONS[action]
    if clip.status == target:
        return clip  # idempoten
    if clip.status not in sources:
        raise ApiError(409, "INVALID_STATE",
                       f"Klip berstatus {clip.status} tidak bisa {ACTION_LABEL[action]}.")
    if target == "approved" and not _duration_ok(parts_of(clip)):
        raise _duration_error()
    clip.status = target
    clip.updated_at = utcnow()
    session.commit()
    return clip


def _check_range(stream: SourceStream, start_ms: int, end_ms: int) -> None:
    if start_ms >= end_ms:
        msg = "Waktu selesai harus setelah waktu mulai."
        raise ApiError(400, "VALIDATION_ERROR", msg, {"end_ms": msg})
    if stream.duration_ms is not None and end_ms > stream.duration_ms:
        msg = "Rentang di luar durasi video."
        raise ApiError(400, "VALIDATION_ERROR", msg, {"end_ms": msg})


def patch(session: Session, clip_id: int, changes: dict[str, Any]) -> tuple[Clip, list[str]]:
    """Edit Klip (FR-015). Mengembalikan (klip, peringatan)."""
    clip = get_clip(session, clip_id)
    if clip.status == "rendering":
        raise ApiError(409, "INVALID_STATE", MSG_LOCKED)
    stream = session.get(SourceStream, clip.source_stream_id)
    warnings: list[str] = []
    if "start_ms" in changes or "end_ms" in changes:
        start = changes.get("start_ms", clip.start_ms)
        end = changes.get("end_ms", clip.end_ms)
        if stream.source_deleted_at:
            raise ApiError(409, "SOURCE_DELETED", MSG_SOURCE_DELETED)
        _check_range(stream, start, end)
        parts = cuts.refit(parts_of(clip), start, end)
        if clip.status in ("approved", "rendered", "render_failed") and not _duration_ok(parts):
            raise _duration_error()
        _apply_parts(clip, parts)
    if "aspect_ratio" in changes or "frame_crop" in changes:
        if stream.source_deleted_at:
            raise ApiError(409, "SOURCE_DELETED", MSG_SOURCE_DELETED)
        if "frame_crop" in changes:
            msg = frame_crop.check(changes["frame_crop"], stream.video_width, stream.video_height)
            if msg:
                raise ApiError(400, "VALIDATION_ERROR", msg, {"frame_crop": msg})
            clip.frame_crop = changes["frame_crop"]
        clip.aspect_ratio = changes.get("aspect_ratio", clip.aspect_ratio)
    if "layout_preset_id" in changes:
        if session.get(LayoutPreset, changes["layout_preset_id"]) is None:
            raise ApiError(400, "VALIDATION_ERROR", "Preset Layout tidak ditemukan.",
                           {"layout_preset_id": "Preset Layout tidak ditemukan."})
        clip.layout_preset_id = changes["layout_preset_id"]
    if "subtitle_style_id" in changes:
        if session.get(SubtitleStyle, changes["subtitle_style_id"]) is None:
            raise ApiError(400, "VALIDATION_ERROR", "Gaya Subtitle tidak ditemukan.",
                           {"subtitle_style_id": "Gaya Subtitle tidak ditemukan."})
        clip.subtitle_style_id = changes["subtitle_style_id"]
    if "subtitle_language" in changes:
        lang = changes["subtitle_language"]
        if lang == "id" and (stream.detected_language or "id") == "id":
            msg = "Stream ini sudah berbahasa Indonesia; terjemahan tidak diperlukan."
            raise ApiError(400, "VALIDATION_ERROR", msg, {"subtitle_language": msg})
        clip.subtitle_language = lang
    for key in ("title", "subtitle_overrides", "translated_lines"):
        if key in changes:
            setattr(clip, key, changes[key])
    if clip.subtitle_language == "id":
        style = session.get(SubtitleStyle, clip.subtitle_style_id)
        if style is not None and style.mode == "word_highlight":  # BR-008
            warnings.append("Terjemahan memakai mode kalimat")
    if clip.status in ("rendered", "render_failed"):  # 03-user-flow §4.3: edit → approved
        if not _duration_ok(parts_of(clip)):
            raise _duration_error()
        clip.status = "approved"
    clip.updated_at = utcnow()
    session.commit()
    return clip, warnings


def set_edit(session: Session, clip_id: int, parts: list[cuts.Part] | None,
             layers: list[dict[str, Any]], source_volume_pct: int,
             texts: list[dict[str, Any]] | None = None) -> Clip:
    """Simpan hasil editor timeline (FR-028, FR-029) secara atomik. `parts`/`texts` None = tetap."""
    clip = get_clip(session, clip_id)
    if clip.status == "rendering":
        raise ApiError(409, "INVALID_STATE", MSG_LOCKED)
    current = parts_of(clip)
    new_parts = current if parts is None else parts
    # kesamaan tuple tidak membandingkan kecepatan/transisi, jadi pakai bentuk lengkap
    if cuts.key(new_parts) != cuts.key(current):
        stream = session.get(SourceStream, clip.source_stream_id)
        if stream.source_deleted_at:
            raise ApiError(409, "SOURCE_DELETED", MSG_SOURCE_DELETED)
        problem = cuts.check(new_parts)
        if problem:
            raise ApiError(400, "VALIDATION_ERROR", problem, {"segments": problem})
        lo, hi = cuts.bounds(new_parts)
        _check_range(stream, lo, hi)
        # kandidat boleh di luar batas, tetapi rentang sumber tidak boleh melewati 10 menit
        # (kecuali memang sudah lebih lebar, mis. Penanda Live panjang yang sedang dipangkas)
        if hi - lo > max(MAX_SPAN_MS, clip.end_ms - clip.start_ms):
            raise _duration_error()
    reviewed = clip.status in ("approved", "rendered", "render_failed")
    if reviewed and not _duration_ok(new_parts):
        raise _duration_error()
    if clip.status in ("rendered", "render_failed"):
        clip.status = "approved"
    _apply_parts(clip, new_parts)
    assets.replace_layers(session, clip, layers, source_volume_pct)
    if texts is not None:
        clip_texts.replace_texts(session, clip, texts)
    session.commit()
    return clip


def defaults(conn: Connection, stream_id: int) -> tuple[int, int, str]:
    """(preset: default Kanal → saran → center_crop, gaya subtitle default, nama Kanal/judul)."""
    row = conn.execute(text(
        "SELECT c.default_layout_preset_id, s.suggested_layout_preset_id, c.name, s.title "
        "FROM source_streams s LEFT JOIN channels c ON c.id = s.channel_id WHERE s.id = :s"),
        {"s": stream_id}).one()
    preset = row[0] or row[1] or conn.execute(text(
        "SELECT id FROM layout_presets WHERE code = 'center_crop' ORDER BY id LIMIT 1")).scalar()
    style = conn.execute(text("SELECT id FROM subtitle_styles WHERE name = :n"),
                         {"n": app_settings.value(conn, "default_subtitle_style")}).scalar() \
        or conn.execute(text("SELECT id FROM subtitle_styles ORDER BY is_builtin DESC, id "
                             "LIMIT 1")).scalar()
    return preset, style, (row[2] or row[3])


def clock(ms: int) -> str:
    s = ms // 1000
    if s >= 3600:
        return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}"
    return f"{s // 60:02d}:{s % 60:02d}"


def create_manual(session: Session, stream_id: int, start_ms: int, end_ms: int) -> Clip:
    stream = get_stream(session, stream_id)
    if stream.source_deleted_at:
        raise ApiError(409, "SOURCE_DELETED", MSG_SOURCE_DELETED)
    _check_range(stream, start_ms, end_ms)
    preset, style, name = defaults(session.connection(), stream_id)
    clip = Clip(source_stream_id=stream_id, origin="manual", status="candidate",
                start_ms=start_ms, end_ms=end_ms, layout_preset_id=preset,
                subtitle_style_id=style, title=f"{name} - {clock(start_ms)}"[:100])
    session.add(clip)
    session.commit()
    layouts.follow_cam(session.get_bind(), [clip.id])
    return clip


def snap(session: Session, clip_id: int, edge: str, position_ms: int) -> dict[str, Any]:
    """Batas Segmen Transkrip terdekat (awal segmen untuk `start`, akhir untuk `end`) ±2 dtk."""
    clip = get_clip(session, clip_id)
    column = "start_ms" if edge == "start" else "end_ms"
    row = session.execute(text(
        f"SELECT id, {column} FROM transcript_segments WHERE source_stream_id = :s "
        f"AND {column} BETWEEN :lo AND :hi ORDER BY abs({column} - :p), id LIMIT 1"),
        {"s": clip.source_stream_id, "lo": position_ms - SNAP_MS, "hi": position_ms + SNAP_MS,
         "p": position_ms}).first()
    if row is None:
        return {"snapped_ms": position_ms, "segment_id": None}
    return {"snapped_ms": row[1], "segment_id": row[0]}


def transcript(session: Session, stream_id: int, from_ms: int, to_ms: int) -> dict[str, Any]:
    get_stream(session, stream_id)
    if to_ms <= from_ms or to_ms - from_ms > TRANSCRIPT_MAX_MS:
        msg = "Rentang transkrip maksimal 30 menit."
        raise ApiError(400, "VALIDATION_ERROR", msg, {"to_ms": msg})
    segments = session.execute(text(
        "SELECT id, start_ms, end_ms, speaker, text FROM transcript_segments "
        "WHERE source_stream_id = :s AND end_ms >= :a AND start_ms <= :b ORDER BY start_ms, id"),
        {"s": stream_id, "a": from_ms, "b": to_ms}).all()
    words: dict[int, list[dict]] = {s.id: [] for s in segments}
    if segments:
        for wid, seg, a, b, word, conf in session.execute(text(
                "SELECT id, segment_id, start_ms, end_ms, word, confidence FROM transcript_words "
                "WHERE segment_id IN (" + ",".join(str(s.id) for s in segments) + ") "
                "ORDER BY start_ms, id")):
            words[seg].append({"id": wid, "start_ms": a, "end_ms": b, "word": word,
                               "confidence": conf})
    return {"segments": [{"id": s.id, "start_ms": s.start_ms, "end_ms": s.end_ms,
                          "speaker": s.speaker, "text": s.text, "words": words[s.id]}
                         for s in segments]}


def timeline(session: Session, stream_id: int, bucket_ms: int) -> dict[str, Any]:
    """Heatmap: tiap ember = Sinyal tertinggi jendela yang beririsan (LLM 0–1, null bila belum)."""
    stream = get_stream(session, stream_id)
    duration = stream.duration_ms or 0
    rows = session.execute(text(
        "SELECT start_ms, end_ms, audio_signal, chat_signal, llm_status, llm_score "
        "FROM highlight_windows WHERE source_stream_id = :s"), {"s": stream_id}).all()
    buckets = []
    for b0 in range(0, max(duration, 1), bucket_ms):
        b1 = b0 + bucket_ms
        hits = [r for r in rows if r.start_ms < b1 and r.end_ms > b0]
        chat = [r.chat_signal for r in hits if r.chat_signal is not None]
        llm = [r.llm_score / 100 for r in hits if r.llm_status == "done" and r.llm_score is not None]
        buckets.append({"start_ms": b0,
                        "audio": round(max((r.audio_signal for r in hits), default=0.0), 4),
                        "chat": round(max(chat), 4) if chat else None,
                        "llm": round(max(llm), 4) if llm else None})
    clip_rows = session.execute(select(Clip.id, Clip.start_ms, Clip.end_ms, Clip.status)
                                .where(Clip.source_stream_id == stream_id)
                                .order_by(Clip.start_ms)).all()
    return {"buckets": buckets,
            "clips": [{"id": i, "start_ms": a, "end_ms": b, "status": st}
                      for i, a, b, st in clip_rows]}


def _active_render_job(session: Session, clip_id: int) -> Job | None:
    return session.scalar(
        select(Job)
        .where(
            Job.clip_id == clip_id,
            Job.job_type == "render",
            Job.purpose == "final",
            Job.status.in_(("queued", "running")),
        )
        .order_by(Job.id.desc())
        .limit(1)
    )


def _is_uploading(session: Session, clip_id: int) -> bool:
    """Windows menolak mengganti berkas hasil render yang sedang dibaca unggahan otomatis."""
    return session.scalar(select(Upload.id).where(
        Upload.clip_id == clip_id, Upload.mode == "auto",
        Upload.status.in_(("pending", "uploading"))).limit(1)) is not None


def render_clip(session: Session, clip_id: int) -> tuple[Clip, Job, bool]:
    """Buat Job `render` final (idempoten bila Job aktif sudah ada). BR-007."""
    clip = get_clip(session, clip_id)
    active = _active_render_job(session, clip.id)
    if active is not None:
        return clip, active, False
    can_rerender = clip.status == "rendered" and needs_rerender(clip, session.connection())
    if clip.status not in ("approved", "render_failed") and not can_rerender:
        raise ApiError(409, "INVALID_STATE", MSG_APPROVE_FIRST)
    if _is_uploading(session, clip.id):
        raise ApiError(409, "INVALID_STATE", MSG_UPLOADING)
    stream = get_stream(session, clip.source_stream_id)
    if stream.source_deleted_at:
        raise ApiError(409, "SOURCE_DELETED", MSG_SOURCE_DELETED)
    if not _duration_ok(parts_of(clip)):
        raise _duration_error()

    job = Job(
        job_type="render",
        status="queued",
        source_stream_id=clip.source_stream_id,
        clip_id=clip.id,
        purpose="final",
        is_heavy=1,
    )
    clip.status = "rendering"
    clip.render_error = None
    clip.updated_at = utcnow()
    session.add(job)
    session.commit()
    session.refresh(job)
    session.refresh(clip)
    return clip, job, True


def render_approved(session: Session, stream_id: int) -> dict[str, Any]:
    """Antrekan render final untuk seluruh Klip `approved`/`render_failed`/butuh render ulang."""
    stream = get_stream(session, stream_id)
    conn = session.connection()
    candidates = list(
        session.scalars(
            select(Clip)
            .where(
                Clip.source_stream_id == stream_id,
                Clip.status.in_(("approved", "render_failed", "rendered")),
            )
            .order_by(Clip.score.desc().nulls_last(), Clip.start_ms, Clip.id)
        )
    )
    targets = [c for c in candidates if c.status != "rendered" or needs_rerender(c, conn)]
    if stream.source_deleted_at:
        return {
            "jobs": [],
            "skipped": [{"clip_id": c.id, "reason": "SOURCE_DELETED"} for c in targets],
        }

    queued: list[tuple[Clip, Job]] = []
    skipped: list[dict[str, Any]] = []
    now = utcnow()
    for clip in targets:
        active = _active_render_job(session, clip.id)
        if active is not None:
            queued.append((clip, active))
            continue
        if _is_uploading(session, clip.id):
            skipped.append({"clip_id": clip.id, "reason": "UPLOADING"})
            continue
        if not _duration_ok(parts_of(clip)):
            skipped.append({"clip_id": clip.id, "reason": "INVALID_DURATION"})
            continue
        job = Job(
            job_type="render",
            status="queued",
            source_stream_id=stream_id,
            clip_id=clip.id,
            purpose="final",
            is_heavy=1,
        )
        clip.status = "rendering"
        clip.render_error = None
        clip.updated_at = now
        session.add(job)
        queued.append((clip, job))

    session.commit()
    for _, job in queued:
        session.refresh(job)
    return {
        "jobs": [{"clip_id": c.id, "job_id": j.id} for c, j in queued],
        "skipped": skipped,
    }


def preview_render_clip(session: Session, clip_id: int, at_ms: int | None = None) -> Job:
    """Buat Job ringan `render` `purpose=preview` 5 detik tanpa mengubah status Klip (FR-017)."""
    clip = get_clip(session, clip_id)
    if clip.status == "rendering":
        raise ApiError(409, "INVALID_STATE", MSG_LOCKED)
    stream = get_stream(session, clip.source_stream_id)
    if stream.source_deleted_at:
        raise ApiError(409, "SOURCE_DELETED", MSG_SOURCE_DELETED)

    parts = parts_of(clip)
    raw_at = clip.start_ms if at_ms is None else int(at_ms)
    latest = max(0, cuts.total_ms(parts) - PREVIEW_DURATION_MS)
    offset = max(0, min(cuts.to_output(parts, raw_at), latest))
    clamped_at = cuts.window(parts, offset, offset + 1)[0][0]

    now = utcnow()
    session.execute(
        text(
            "UPDATE jobs SET status = 'cancelled', finished_at = :now, updated_at = :now "
            "WHERE clip_id = :cid AND job_type = 'render' AND purpose = 'preview' "
            "AND status = 'queued'"
        ),
        {"now": now, "cid": clip.id},
    )
    job = Job(
        job_type="render",
        status="queued",
        source_stream_id=clip.source_stream_id,
        clip_id=clip.id,
        purpose="preview",
        preview_at_ms=clamped_at,
        is_heavy=0,
    )
    session.add(job)
    session.commit()
    session.refresh(job)
    return job


def transcribe_clip(session: Session, clip_id: int) -> tuple[Job | None, bool]:
    """Jadwalkan Job `transcribe` berrentang untuk bagian klip yang belum ditranskripsi."""
    from klipin.worker.handlers import transcribe as transcribe_handler

    clip = get_clip(session, clip_id)
    if clip.status == "rendering":
        raise ApiError(409, "INVALID_STATE", MSG_LOCKED)
    stream = get_stream(session, clip.source_stream_id)
    if stream.source_deleted_at:
        raise ApiError(409, "SOURCE_DELETED", MSG_SOURCE_DELETED)

    active = session.scalar(
        select(Job)
        .where(
            Job.clip_id == clip.id,
            Job.job_type == "transcribe",
            Job.status.in_(("queued", "running")),
        )
        .order_by(Job.id.desc())
        .limit(1)
    )
    if active is not None:
        return active, False

    pad_ms = 2_000
    s = max(0, clip.start_ms - pad_ms)
    e = min(stream.duration_ms, clip.end_ms + pad_ms) if stream.duration_ms else clip.end_ms + pad_ms
    if e <= s:
        return None, True

    done_ranges = [
        (int(r[0]), int(r[1]))
        for r in session.execute(
            text(
                "SELECT start_ms, end_ms FROM transcription_chunks "
                "WHERE source_stream_id = :s AND status = 'done' ORDER BY start_ms ASC"
            ),
            {"s": clip.source_stream_id},
        ).all()
    ]
    plan = transcribe_handler.plan_uncovered_chunks(s, e, done_ranges)
    if not plan:
        return None, True

    job = Job(
        job_type="transcribe",
        status="queued",
        source_stream_id=clip.source_stream_id,
        clip_id=clip.id,
        scope_start_ms=s,
        scope_end_ms=e,
        is_heavy=0,
    )
    session.add(job)
    if clip.status in ("rendered", "render_failed"):
        # subtitle akan bertambah → hasil lama usang; sama seperti terjemahan (edit → approved)
        clip.status = "approved"
        clip.updated_at = utcnow()
    session.commit()
    session.refresh(job)
    return job, False


_DETECTOR_LOCK = threading.Lock()
_PREVIEW_DETECTOR: FaceDetector | None = None


def _preview_detector() -> FaceDetector:
    global _PREVIEW_DETECTOR
    if _PREVIEW_DETECTOR is None:
        _PREVIEW_DETECTOR = FaceDetector()
    return _PREVIEW_DETECTOR


def _preview_video_dims(video: Path, db_w: Any, db_h: Any) -> tuple[int, int]:
    if db_w and db_h and int(db_w) > 0 and int(db_h) > 0:
        return int(db_w), int(db_h)
    cap = cv2.VideoCapture(str(video))
    try:
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    finally:
        cap.release()
    if w <= 0 or h <= 0:
        raise ApiError(500, "INTERNAL_ERROR", "Dimensi video sumber tidak terbaca.")
    return w, h


def crop_path_preview(session: Session, clip_id: int, preset_code: str | None = None) -> dict[str, Any]:
    """Hitung dan cache jalur crop ternormalisasi untuk pratinjau IRL/Podcast pada Klip."""
    clip = get_clip(session, clip_id)
    stream = get_stream(session, clip.source_stream_id)
    if preset_code is None:
        preset = session.get(LayoutPreset, clip.layout_preset_id)
        target_code = preset.code if preset else "center_crop"
        params = dict(preset.params or {}) if preset else {}
    else:
        target_code = preset_code
        preset = session.scalar(select(LayoutPreset).where(LayoutPreset.code == target_code))
        params = dict(preset.params or {}) if preset else {}

    empty = {
        "clip_id": clip.id,
        "preset": target_code,
        "start_ms": clip.start_ms,
        "end_ms": clip.end_ms,
        "crop_w_pct": round(9 / 16 * 9 / 16, 6),
        "hard_cuts": target_code == "podcast",
        "active_source": None,
        "faces_found": 0,
        "samples": 0,
        "pending_slice": False,
        "points": [],
    }
    if target_code not in {"irl", "podcast"}:
        return empty
    if stream.source_deleted_at or not stream.video_path:
        return empty
    if clip.end_ms - clip.start_ms > CROP_PREVIEW_MAX_MS:
        return {**empty, "too_long": True}  # render tetap mengikuti wajah (berjalan sebagai Job)

    raw_video = Path(str(stream.video_path))
    if not raw_video.is_file():
        return empty

    if slices.is_audio_only_source(raw_video):
        sl = slices.find_cached_slice(stream.id, clip.start_ms, clip.end_ms)
        if sl is None:
            return {**empty, "pending_slice": True}
        video = sl.path
        source_offset_ms = sl.start_ms
    else:
        video = raw_video
        source_offset_ms = 0

    src_w, src_h = _preview_video_dims(video, stream.video_width, stream.video_height)
    crop_w, _ = crop_path.crop_size(src_w, src_h)
    crop_w_pct = round(crop_w / src_w, 6)

    conn = session.connection()
    turns: list[crop_path.Turn] = []
    if target_code == "podcast":
        rows = conn.execute(
            text(
                "SELECT start_ms, end_ms, speaker FROM transcript_segments "
                "WHERE source_stream_id = :s AND end_ms > :a AND start_ms < :b ORDER BY start_ms, id"
            ),
            {"s": stream.id, "a": clip.start_ms, "b": clip.end_ms},
        ).all()
        for a, b, speaker in rows:
            if speaker:
                t0 = max(0, int(a) - clip.start_ms)
                t1 = max(t0 + 1, int(b) - clip.start_ms)
                turns.append(crop_path.Turn(t0, t1, str(speaker)))

    st = video.stat()
    sig_payload = json.dumps(
        {
            "v": 4,
            "mtime_ns": st.st_mtime_ns,
            "size": st.st_size,
            "preset": target_code,
            "params": params,
            "turns": [(t.start_ms, t.end_ms, t.speaker) for t in turns],
        },
        sort_keys=True,
    ).encode("utf-8")
    sig = hashlib.sha256(sig_payload).hexdigest()[:16]
    cache_dir = get_config().klipin_home / "streams" / str(stream.id) / "cache"
    cache_file = cache_dir / f"crop_path_{clip.id}_{target_code}_{clip.start_ms}_{clip.end_ms}_{sig}.json"
    if cache_file.is_file() and cache_file.stat().st_size > 0:
        return json.loads(cache_file.read_text(encoding="utf-8"))

    start_off = max(0, int(clip.start_ms) - source_offset_ms)
    end_off = max(1, int(clip.end_ms) - source_offset_ms)
    if target_code == "irl":
        with _DETECTOR_LOCK:
            det = _preview_detector()
            samples = crop_path.sample_faces(
                video,
                start_off,
                end_off,
                det.detect,
                fps=2,
                frame_width=640,
            )
        path = crop_path.irl_path(
            samples,
            src_w,
            src_h,
            max_pan_pct_per_s=float(params.get("max_pan_pct_per_s", 5.0)),
        )
        active_source = "visual"
        points_out = [{"t_ms": int(t), "x_pct": round(x / src_w, 5)} for t, x in path.points]
    else:
        with _DETECTOR_LOCK:
            det = _preview_detector()
            samples, multi_activity = crop_path.sample_faces_multi_activity(
                video,
                start_off,
                end_off,
                det.detect,
                fps=3,
                frame_width=640,
            )
        path, chosen_tracks, active_source = crop_path.auto_podcast_path(
            samples,
            multi_activity,
            turns,
            src_w,
            src_h,
            switch_hold_ms=int(params.get("switch_hold_ms", 1500)),
        )
        points_out = [
            {"t_ms": int(t), "x_pct": round(x / src_w, 5), "track": int(tr)}
            for (t, x), tr in zip(path.points, chosen_tracks, strict=False)
        ]

    payload = {
        "clip_id": clip.id,
        "preset": target_code,
        "start_ms": clip.start_ms,
        "end_ms": clip.end_ms,
        "crop_w_pct": crop_w_pct,
        "hard_cuts": target_code == "podcast",
        "active_source": active_source,
        "faces_found": sum(1 for _, fs in samples if fs),
        "samples": len(samples),
        "pending_slice": False,
        "points": points_out,
    }
    cache_dir.mkdir(parents=True, exist_ok=True)
    tmp = cache_file.with_name(f".{cache_file.name}.{os.getpid()}.tmp")
    tmp.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
    tmp.replace(cache_file)
    return payload
