"""Lokasi FFmpeg/FFprobe (env `KLIPIN_FFMPEG_PATH` atau PATH) dan durasi media via FFprobe."""

import json
import subprocess
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

from klipin.config import get_config
from klipin.doctor import find_ffmpeg

MSG_NO_FFMPEG = "FFmpeg tidak ditemukan. Jalankan `klipin doctor` untuk mengeceknya."


@dataclass(frozen=True)
class VideoInfo:
    duration_ms: int | None
    width: int | None
    height: int | None
    fps: float | None
    has_video: bool = True
    has_audio: bool = False


def ffmpeg_bin() -> str:
    ffmpeg, _ = find_ffmpeg(get_config())
    if not ffmpeg:
        raise RuntimeError(MSG_NO_FFMPEG)
    return ffmpeg


def ffprobe_bin() -> str:
    _, ffprobe = find_ffmpeg(get_config())
    if not ffprobe:
        raise RuntimeError(MSG_NO_FFMPEG)
    return ffprobe


def duration_ms(path: Path) -> int:
    """Durasi container dalam milidetik. Gagal baca -> `ValueError`."""
    out = subprocess.run(
        [ffprobe_bin(), "-v", "error", "-show_entries", "format=duration", "-of", "json",
         str(path)], capture_output=True, text=True, timeout=60, check=False)
    try:
        return round(float(json.loads(out.stdout)["format"]["duration"]) * 1000)
    except (ValueError, KeyError, TypeError):
        raise ValueError(f"durasi tidak terbaca: {path}: {out.stderr.strip()[:300]}") from None


def format_names(path: Path) -> list[str]:
    """Nama demuxer yang dikenali FFprobe untuk isi file. Gagal baca -> `ValueError`."""
    out = subprocess.run(
        [ffprobe_bin(), "-v", "error", "-show_entries", "format=format_name", "-of", "json",
         str(path)], capture_output=True, text=True, timeout=60, check=False)
    try:
        return str(json.loads(out.stdout)["format"]["format_name"]).split(",")
    except (ValueError, KeyError, TypeError):
        raise ValueError(f"format tidak terbaca: {path}") from None


def _parse_fps(raw: str | None) -> float | None:
    if not raw or raw in {"0/0", "0"}:
        return None
    try:
        fps = float(Fraction(raw))
    except (ValueError, ZeroDivisionError):
        return None
    return fps if fps > 0 else None


def probe_video(path: Path) -> VideoInfo:
    """Baca durasi, dimensi, FPS, dan keberadaan trek video/audio via FFprobe."""
    out = subprocess.run(
        [ffprobe_bin(), "-v", "error",
         "-show_entries", "stream=codec_type,width,height,avg_frame_rate,r_frame_rate",
         "-show_entries", "format=duration", "-of", "json", str(path)],
        capture_output=True, text=True, timeout=60, check=False,
    )
    if out.returncode != 0:
        raise ValueError(f"metadata video tidak terbaca: {path}: {out.stderr.strip()[:300]}")
    try:
        payload = json.loads(out.stdout)
    except ValueError:
        raise ValueError(f"metadata video tidak valid: {path}") from None
    fmt = payload.get("format") or {}
    streams = payload.get("streams") or []
    video_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    has_audio = any(s.get("codec_type") == "audio" for s in streams)
    dur = fmt.get("duration")
    dur_ms = round(float(dur) * 1000) if dur is not None else None
    w = int(video_stream["width"]) if video_stream and video_stream.get("width") else None
    h = int(video_stream["height"]) if video_stream and video_stream.get("height") else None
    fps = (
        (_parse_fps(video_stream.get("avg_frame_rate"))
         or _parse_fps(video_stream.get("r_frame_rate")))
        if video_stream
        else None
    )
    return VideoInfo(
        duration_ms=dur_ms,
        width=w,
        height=h,
        fps=fps,
        has_video=video_stream is not None,
        has_audio=has_audio,
    )
