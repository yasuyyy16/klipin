"""Media dari disk lokal (06-api.md §3 `GET /media/...`). Path selalu dari ID di DB."""

import io
import subprocess
import urllib.parse
from pathlib import Path
from typing import Annotated

import structlog
from fastapi import APIRouter, Query, Request
from fastapi.responses import FileResponse, Response

from klipin import assets, script_video, scripts
from klipin.api.deps import DbSession
from klipin.api.errors import ApiError
from klipin.config import get_config
from klipin.db.models import Clip, ScriptAnimation, SourceStream
from klipin.media import slices, ytdlp
from klipin.media.probe import ffmpeg_bin
from klipin.worker.handlers.record_live import SEGMENT_PATTERN, segments_dir_for
from klipin.worker.handlers.render import preview_video_path

log = structlog.get_logger(__name__)
router = APIRouter(prefix="/api/v1/media", tags=["media"])
FRAME_TIMEOUT_S = 15
MSG_SOURCE_DELETED = "Video sumber sudah dihapus."


def stream_video(db: DbSession, stream_id: int) -> tuple[SourceStream, Path]:
    stream = db.get(SourceStream, stream_id)
    if stream is None:
        raise ApiError(404, "NOT_FOUND", "Stream Sumber tidak ditemukan.")
    if stream.source_deleted_at:
        raise ApiError(409, "SOURCE_DELETED", MSG_SOURCE_DELETED)
    if not stream.video_path or not Path(stream.video_path).is_file():
        raise ApiError(409, "INVALID_STATE", "Video sumber belum tersedia.")
    return stream, Path(stream.video_path)


@router.get("/assets/{asset_id}")
def asset_file(asset_id: int, db: DbSession) -> FileResponse:
    asset = assets.get_asset(db, asset_id)
    path = assets.file_path(asset.id, asset.ext)
    if not path.is_file():
        raise ApiError(404, "NOT_FOUND", "File tidak ditemukan.")
    return FileResponse(path, media_type=assets.CONTENT_TYPES[asset.ext],
                        headers={"X-Content-Type-Options": "nosniff"})


@router.get("/streams/{stream_id}/frame")
def stream_frame(stream_id: int, db: DbSession,
                 t_ms: Annotated[int, Query(ge=0)] = 0,
                 w: Annotated[int, Query(ge=16, le=1280)] = 640) -> Response:
    """Satu frame JPEG pada `t_ms` (FFmpeg seek), lebar `w` px (≤ 1280), cache 60 detik."""
    stream, video = stream_video(db, stream_id)
    if stream.duration_ms is not None and t_ms > stream.duration_ms:
        raise ApiError(400, "VALIDATION_ERROR", "Waktu di luar durasi video.",
                       {"t_ms": "Waktu di luar durasi video."})
    width = w - w % 2
    if slices.is_audio_only_source(video):
        try:
            raw = slices.remote_frame_jpeg(
                stream_id, stream.source_url, t_ms, width, timeout_s=FRAME_TIMEOUT_S
            )
        except (ytdlp.YtdlpError, RuntimeError, subprocess.SubprocessError, OSError) as exc:
            log.warning("frame remote gagal", stream_id=stream_id, t_ms=t_ms, error=str(exc))
            raise ApiError(502, "UPSTREAM_ERROR", "Frame tidak bisa dibuat dari video sumber.") from exc
        return Response(raw, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=60"})

    raw = _jpeg_frame(video, t_ms, width, "Frame tidak bisa dibuat dari video sumber.",
                      stream_id=stream_id)
    return Response(raw, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=60"})


def _jpeg_frame(video: Path, t_ms: int, width: int, error_msg: str, **log_ctx: object) -> bytes:
    result = subprocess.run(
        [ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-ss", f"{t_ms / 1000:.3f}",
         "-i", str(video), "-frames:v", "1", "-vf", f"scale={width}:-2", "-c:v", "mjpeg",
         "-q:v", "4", "-f", "image2", "pipe:1"],
        capture_output=True, timeout=FRAME_TIMEOUT_S, check=False)
    if result.returncode != 0 or not result.stdout:
        log.warning("frame gagal", t_ms=t_ms, error=result.stderr.decode(errors="replace")[-300:],
                    **log_ctx)
        raise ApiError(502, "UPSTREAM_ERROR", error_msg)
    return result.stdout


@router.get("/assets/{asset_id}/frame")
def asset_frame(asset_id: int, db: DbSession,
                t_ms: Annotated[int, Query(ge=0)] = 0,
                w: Annotated[int, Query(ge=16, le=640)] = 160) -> Response:
    """Satu frame JPEG dari file video pustaka (gambar mini di pustaka & timeline)."""
    asset = assets.get_asset(db, asset_id)
    if asset.kind != "video":
        msg = "Gambar mini frame hanya untuk file video."
        raise ApiError(400, "VALIDATION_ERROR", msg, {"asset_id": msg})
    path = assets.file_path(asset.id, asset.ext)
    if not path.is_file():
        raise ApiError(404, "NOT_FOUND", "File tidak ditemukan.")
    # seek tepat di ujung file bisa tidak menghasilkan frame
    at = min(t_ms, max(0, (asset.duration_ms or 0) - 100))
    raw = _jpeg_frame(path, at, w - w % 2, "Gambar mini tidak bisa dibuat dari file ini.",
                      asset_id=asset_id)
    # isi file pustaka tidak pernah berubah, jadi gambar mini boleh disimpan lama di browser
    return Response(raw, media_type="image/jpeg",
                    headers={"Cache-Control": "private, max-age=86400"})


@router.get("/streams/{stream_id}/source")
def stream_source(stream_id: int, db: DbSession) -> FileResponse:
    """Video sumber untuk pratinjau P-04/P-05; mendukung HTTP Range (206)."""
    _, video = stream_video(db, stream_id)
    media_type = "video/mp4" if video.suffix.lower() in (".mp4", ".m4v") else None
    return FileResponse(video, media_type=media_type)


@router.get("/clips/{clip_id}/source")
def clip_source(
    clip_id: int,
    db: DbSession,
    start_ms: Annotated[int | None, Query(ge=0)] = None,
    end_ms: Annotated[int | None, Query(ge=1)] = None,
) -> FileResponse:
    """Potongan video sumber Klip (Mode Ringan) atau video sumber penuh stream."""
    clip = db.get(Clip, clip_id)
    if clip is None:
        raise ApiError(404, "NOT_FOUND", "Klip tidak ditemukan.")
    stream, video = stream_video(db, clip.source_stream_id)
    if not slices.is_audio_only_source(video):
        media_type = "video/mp4" if video.suffix.lower() in (".mp4", ".m4v") else None
        return FileResponse(video, media_type=media_type)
    req_start = clip.start_ms if start_ms is None else start_ms
    req_end = clip.end_ms if end_ms is None else end_ms
    if req_end <= req_start:
        raise ApiError(400, "VALIDATION_ERROR", "Rentang waktu tidak valid.")
    try:
        sl = slices.ensure_clip_slice(
            stream.id, stream.source_url, req_start, req_end, duration_ms=stream.duration_ms
        )
    except (ytdlp.YtdlpError, OSError) as exc:
        log.warning("unduh potongan pratinjau gagal", clip_id=clip_id, error=str(exc))
        raise ApiError(502, "UPSTREAM_ERROR", "Gagal mengunduh potongan video klip.") from exc
    return FileResponse(sl.path, media_type="video/mp4")


def _rendered_clip_file(db: DbSession, clip_id: int, column: str, missing_msg: str) -> Path:
    clip = db.get(Clip, clip_id)
    if clip is None:
        raise ApiError(404, "NOT_FOUND", "Klip tidak ditemukan.")
    raw_path = getattr(clip, column)
    if not raw_path or not Path(raw_path).is_file():
        raise ApiError(404, "NOT_FOUND", missing_msg)
    return Path(raw_path)


@router.get("/clips/{clip_id}/video")
def clip_video(clip_id: int, db: DbSession, download: bool = False) -> FileResponse:
    """Video MP4 hasil render Klip (Range, opsional `?download=1`)."""
    video = _rendered_clip_file(db, clip_id, "output_video_path", "File video hasil render belum tersedia.")
    return FileResponse(
        video,
        media_type="video/mp4",
        filename=video.name if download else None,
        content_disposition_type="attachment" if download else "inline",
    )


@router.get("/clips/{clip_id}/srt")
def clip_srt(clip_id: int, db: DbSession) -> FileResponse:
    """File subtitle .srt hasil render Klip."""
    srt = _rendered_clip_file(db, clip_id, "output_srt_path", "File subtitle .srt belum tersedia.")
    return FileResponse(srt, media_type="application/x-subrip", filename=srt.name)


@router.get("/clips/{clip_id}/preview")
def clip_preview(clip_id: int, db: DbSession) -> FileResponse:
    """Video MP4 pratinjau 5 detik hasil render Klip (Range)."""
    clip = db.get(Clip, clip_id)
    if clip is None:
        raise ApiError(404, "NOT_FOUND", "Klip tidak ditemukan.")
    video = preview_video_path(get_config().klipin_home, clip.source_stream_id, clip.id)
    if not video.is_file():
        raise ApiError(404, "NOT_FOUND", "File pratinjau render belum tersedia.")
    return FileResponse(
        video,
        media_type="video/mp4",
        content_disposition_type="inline",
        headers={"Cache-Control": "no-store"},
    )


@router.get("/streams/{stream_id}/live.m3u8")
def stream_live_playlist(stream_id: int, request: Request, db: DbSession) -> Response:
    """Playlist HLS event berisi segmen live yang sudah terekam."""
    stream = db.get(SourceStream, stream_id)
    if stream is None:
        raise ApiError(404, "NOT_FOUND", "Stream Sumber tidak ditemukan.")
    playlist = segments_dir_for(stream_id) / "live.m3u8"
    if not playlist.is_file():
        raise ApiError(404, "NOT_FOUND", "Playlist live belum tersedia.")
    token = request.query_params.get("t", "")
    suffix = f"?t={urllib.parse.quote(token)}" if token else ""
    out_lines: list[str] = []
    for line in playlist.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and SEGMENT_PATTERN.fullmatch(stripped):
            out_lines.append(f"/api/v1/media/streams/{stream_id}/segments/{stripped}{suffix}")
        else:
            out_lines.append(line)
    return Response(
        "\n".join(out_lines) + "\n",
        media_type="application/vnd.apple.mpegurl",
        headers={"Cache-Control": "no-cache"},
    )


@router.get("/streams/{stream_id}/segments/{name}")
def stream_live_segment(stream_id: int, name: str, db: DbSession) -> FileResponse:
    """File segmen .ts live sementara (mendukung Range 206)."""
    stream = db.get(SourceStream, stream_id)
    if stream is None:
        raise ApiError(404, "NOT_FOUND", "Stream Sumber tidak ditemukan.")
    if not SEGMENT_PATTERN.fullmatch(name):
        raise ApiError(404, "NOT_FOUND", "Segmen live tidak ditemukan.")
    seg_path = segments_dir_for(stream_id) / name
    if not seg_path.is_file():
        raise ApiError(404, "NOT_FOUND", "Segmen live tidak ditemukan.")
    return FileResponse(seg_path, media_type="video/mp2t", headers={"Cache-Control": "no-cache"})


@router.get("/scripts/{script_id}/scenes/{index}/voice")
def scene_voice(script_id: int, index: int, db: DbSession) -> Response:
    """Suara satu adegan Naskah (WAV), disusun dari suara per kalimatnya."""
    timing = script_video.timeline(db, scripts.get(db, script_id))
    if timing is None or not 0 <= index < len(timing):
        raise ApiError(404, "NOT_FOUND", "Suara adegan ini belum dibuat.")
    out = io.BytesIO()
    script_video.write_wav(out, script_video.scene_pcm(script_id, timing[index]))
    return Response(out.getvalue(), media_type="audio/wav", headers={"Cache-Control": "no-cache"})


@router.get("/scripts/{script_id}/output")
def script_output(script_id: int, db: DbSession, download: bool = False) -> FileResponse:
    """MP4 hasil render Naskah (Range, opsional `?download=1`)."""
    video = script_video.output_file(scripts.get(db, script_id), "output_video_path")
    if video is None:
        raise ApiError(404, "NOT_FOUND", "Video naskah ini belum dirender.")
    return FileResponse(video, media_type="video/mp4", filename=video.name if download else None,
                        content_disposition_type="attachment" if download else "inline",
                        headers={"Cache-Control": "no-cache"})


@router.get("/scripts/{script_id}/srt")
def script_srt(script_id: int, db: DbSession) -> FileResponse:
    srt = script_video.output_file(scripts.get(db, script_id), "output_srt_path")
    if srt is None:
        raise ApiError(404, "NOT_FOUND", "File subtitle .srt belum tersedia.")
    return FileResponse(srt, media_type="application/x-subrip", filename=srt.name)


@router.get("/scripts/{script_id}/animations/{animation_id}")
def script_animation(script_id: int, animation_id: int, db: DbSession) -> FileResponse:
    """Video animasi satu adegan, tanpa suara dan subtitle."""
    row = db.get(ScriptAnimation, animation_id)
    if row is None or row.script_id != script_id:
        raise ApiError(404, "NOT_FOUND", "Animasi adegan tidak ditemukan.")
    path = script_video.animation_path(script_id, animation_id)
    if not path.is_file():
        raise ApiError(404, "NOT_FOUND", "File animasi adegan tidak ditemukan.")
    # isi satu id tidak pernah berubah, jadi boleh disimpan lama di browser
    return FileResponse(path, media_type="video/mp4",
                        headers={"Cache-Control": "private, max-age=86400"})
