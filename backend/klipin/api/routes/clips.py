"""Klip & data review stream (FR-014, FR-015)."""

from typing import Annotated, Literal

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from klipin import clips, cuts, subtitles
from klipin.api.deps import DbSession
from klipin.api.errors import ApiError
from klipin.api.routes.media import stream_video
from klipin.api.schemas.clips import (
    NOT_NULLABLE,
    ClipCreateRequest,
    ClipEditRequest,
    ClipPatchRequest,
    PreparePreviewRequest,
    PreviewRenderRequest,
    SnapRequest,
    TranslateRequest,
)
from klipin.api.schemas.jobs import JobResponse
from klipin.config import get_config
from klipin.media import slices, waveform, ytdlp

router = APIRouter(prefix="/api/v1", tags=["clips"])


@router.get("/streams/{stream_id}/clips")
def list_stream_clips(stream_id: int, db: DbSession, status: str | None = None,
                      sort: Annotated[str, Query(pattern="^(score|start)$")] = "score",
                      limit: Annotated[int, Query(ge=1, le=200)] = 50,
                      offset: Annotated[int, Query(ge=0)] = 0) -> dict:
    statuses = [s.strip() for s in status.split(",") if s.strip()] if status else None
    if statuses and not set(statuses) <= clips.CLIP_STATUSES:
        raise ApiError(400, "VALIDATION_ERROR", "Input tidak valid.",
                       {"status": "Nilai tidak valid."})
    items, total = clips.list_clips(db, stream_id, statuses, sort, limit, offset)
    return {"items": items, "total": total}


@router.post("/streams/{stream_id}/clips", status_code=201)
def create_manual_clip(stream_id: int, body: ClipCreateRequest, db: DbSession) -> dict:
    clip = clips.create_manual(db, stream_id, body.start_ms, body.end_ms)
    return clips.detail(db, clip)


@router.get("/clips/{clip_id}")
def get_clip(clip_id: int, db: DbSession) -> dict:
    return clips.detail(db, clips.get_clip(db, clip_id))


@router.get("/clips/{clip_id}/crop-path")
def get_clip_crop_path(
    clip_id: int,
    db: DbSession,
    preset: Literal["irl", "podcast"] | None = None,
) -> dict:
    return clips.crop_path_preview(db, clip_id, preset)


@router.patch("/clips/{clip_id}")
def patch_clip(clip_id: int, body: ClipPatchRequest, db: DbSession) -> dict:
    changes = body.model_dump(exclude_unset=True)
    nulls = {k: "Wajib diisi." for k in NOT_NULLABLE if k in changes and changes[k] is None}
    if nulls:
        raise ApiError(400, "VALIDATION_ERROR", "Input tidak valid.", nulls)
    clip, warnings = clips.patch(db, clip_id, changes)
    return {**clips.detail(db, clip), "warnings": warnings}


@router.put("/clips/{clip_id}/edit")
def put_clip_edit(clip_id: int, body: ClipEditRequest, db: DbSession) -> dict:
    parts = (None if body.segments is None
             else [cuts.Piece(item.start_ms, item.end_ms, round(item.speed, 2), item.transition)
                   for item in body.segments])
    layers = [item.model_dump() for item in body.layers]
    texts = None if body.texts is None else [item.model_dump() for item in body.texts]
    clip = clips.set_edit(db, clip_id, parts, layers, body.source_volume_pct, texts)
    return clips.detail(db, clip)


def _transition(clip_id: int, action: str, db: DbSession) -> dict:
    clip = clips.transition(db, clip_id, action)
    return {"id": clip.id, "status": clip.status}


@router.post("/clips/{clip_id}/approve")
def approve(clip_id: int, db: DbSession) -> dict:
    return _transition(clip_id, "approve", db)


@router.post("/clips/{clip_id}/reject")
def reject(clip_id: int, db: DbSession) -> dict:
    return _transition(clip_id, "reject", db)


@router.post("/clips/{clip_id}/restore")
def restore(clip_id: int, db: DbSession) -> dict:
    return _transition(clip_id, "restore", db)


@router.post("/clips/{clip_id}/unapprove")
def unapprove(clip_id: int, db: DbSession) -> dict:
    return _transition(clip_id, "unapprove", db)


@router.post("/clips/{clip_id}/snap")
def snap(clip_id: int, body: SnapRequest, db: DbSession) -> dict:
    return clips.snap(db, clip_id, body.edge, body.position_ms)


@router.get("/clips/{clip_id}/subtitles")
def clip_subtitles(clip_id: int, db: DbSession) -> dict:
    clip = clips.get_clip(db, clip_id)
    return subtitles.build_subtitles(db.connection(), clip).to_dict()


@router.post("/clips/{clip_id}/translate")
def translate_clip(clip_id: int, db: DbSession, body: TranslateRequest | None = None) -> dict:
    target = body.target if body else "id"
    force = body.force if body else False
    return subtitles.translate_clip(db, clip_id, target=target, force=force)


@router.post("/clips/{clip_id}/check-subtitles")
def check_clip_subtitles(clip_id: int, db: DbSession) -> dict:
    return subtitles.check_clip(db, clip_id)


@router.post("/clips/{clip_id}/transcribe")
def transcribe_clip(clip_id: int, db: DbSession) -> JSONResponse:
    job, already = clips.transcribe_clip(db, clip_id)
    if job is None:
        return JSONResponse({"job": None, "already_transcribed": already}, status_code=200)
    return JSONResponse(
        {"job": JobResponse.model_validate(job).model_dump(mode="json"), "already_transcribed": False},
        status_code=202,
    )


@router.post("/clips/{clip_id}/prepare-preview")
def prepare_preview(
    clip_id: int,
    db: DbSession,
    body: PreparePreviewRequest | None = None,
) -> dict:
    clip = clips.get_clip(db, clip_id)
    stream, video = stream_video(db, clip.source_stream_id)
    if not slices.is_audio_only_source(video):
        return {
            "audio_only": False,
            "slice_start_ms": 0,
            "slice_end_ms": stream.duration_ms,
            "url": f"/api/v1/media/streams/{stream.id}/source",
        }
    req_start = clip.start_ms if body is None or body.start_ms is None else body.start_ms
    req_end = clip.end_ms if body is None or body.end_ms is None else body.end_ms
    if req_end <= req_start:
        raise ApiError(400, "VALIDATION_ERROR", "Rentang waktu tidak valid.")
    try:
        sl = slices.ensure_clip_slice(
            stream.id, stream.source_url, req_start, req_end, duration_ms=stream.duration_ms
        )
    except (ytdlp.YtdlpError, OSError) as exc:
        raise ApiError(502, "UPSTREAM_ERROR", "Gagal mengunduh potongan video klip.") from exc
    return {
        "audio_only": True,
        "slice_start_ms": sl.start_ms,
        "slice_end_ms": sl.end_ms,
        "url": f"/api/v1/media/clips/{clip.id}/source?start_ms={sl.start_ms}&end_ms={sl.end_ms}",
    }


@router.post("/clips/{clip_id}/preview-render", status_code=202)
def preview_render_clip(
    clip_id: int,
    db: DbSession,
    body: PreviewRenderRequest | None = None,
) -> dict:
    at_ms = body.at_ms if body is not None else None
    job = clips.preview_render_clip(db, clip_id, at_ms)
    return {"job": JobResponse.model_validate(job).model_dump(mode="json")}


@router.post("/clips/{clip_id}/render")
def render_clip(clip_id: int, db: DbSession) -> JSONResponse:
    clip, job, created = clips.render_clip(db, clip_id)
    payload = {
        "clip": {"id": clip.id, "status": clip.status},
        "job": JobResponse.model_validate(job).model_dump(mode="json"),
    }
    return JSONResponse(payload, status_code=202 if created else 200)


@router.post("/streams/{stream_id}/clips/render-approved", status_code=202)
def render_approved_clips(stream_id: int, db: DbSession) -> dict:
    return clips.render_approved(db, stream_id)


@router.get("/streams/{stream_id}/transcript")
def stream_transcript(stream_id: int, db: DbSession, from_ms: Annotated[int, Query(ge=0)],
                      to_ms: Annotated[int, Query(gt=0)]) -> dict:
    return clips.transcript(db, stream_id, from_ms, to_ms)


@router.get("/streams/{stream_id}/timeline")
def stream_timeline(stream_id: int, db: DbSession,
                    bucket_ms: Annotated[int, Query(ge=1000, le=600_000)] = 30_000) -> dict:
    return clips.timeline(db, stream_id, bucket_ms)


@router.get("/streams/{stream_id}/waveform")
def stream_waveform(stream_id: int, db: DbSession, from_ms: Annotated[int, Query(ge=0)],
                    to_ms: Annotated[int, Query(gt=0)],
                    points: Annotated[int, Query(ge=1, le=waveform.MAX_POINTS)] = 1200) -> dict:
    if to_ms <= from_ms or to_ms - from_ms > waveform.MAX_RANGE_MS:
        msg = "Rentang waveform maksimal 10 menit."
        raise ApiError(400, "VALIDATION_ERROR", msg, {"to_ms": msg})
    _, video = stream_video(db, stream_id)
    cache = get_config().klipin_home / "streams" / str(stream_id) / "cache"
    return {"from_ms": from_ms, "to_ms": to_ms,
            "peaks": waveform.peaks(video, from_ms, to_ms, points, cache)}
