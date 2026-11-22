"""Cache potongan video on-demand (`slices/`) dan ekstraksi frame jarak jauh untuk Mode Ringan."""

from __future__ import annotations

import re
import subprocess
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from klipin.config import get_config
from klipin.media import fake as fake_media
from klipin.media import ytdlp
from klipin.media.probe import ffmpeg_bin

AUDIO_EXTENSIONS = {".m4a", ".opus", ".ogg", ".flac", ".aac", ".mp3", ".wav"}
SLICE_PAD_MS = 3000
SLICE_NAME_RE = re.compile(r"^slice_(\d+)_(\d+)\.mp4$")
REMOTE_URL_TTL_S = 600.0
FRAME_TIMEOUT_S = 20.0

_LOCKS_GUARD = threading.Lock()
_STREAM_LOCKS: dict[int, threading.Lock] = {}
_REMOTE_URL_CACHE: dict[int, tuple[str, float]] = {}


@dataclass(frozen=True)
class ClipSlice:
    """Satu file MP4 potongan lokal yang mencakup [start_ms, end_ms] stream."""

    path: Path
    start_ms: int
    end_ms: int


def is_audio_only_source(path: str | Path | None) -> bool:
    """True bila Stream Sumber Mode Ringan (hanya mengunduh audio, tanpa video penuh)."""
    if not path:
        return False
    p = Path(path)
    return p.stem == "source_audio" or p.suffix.lower() in AUDIO_EXTENSIONS


def slices_dir(stream_id: int) -> Path:
    return get_config().klipin_home / "streams" / str(stream_id) / "slices"


def _stream_lock(stream_id: int) -> threading.Lock:
    with _LOCKS_GUARD:
        lock = _STREAM_LOCKS.get(stream_id)
        if lock is None:
            lock = threading.Lock()
            _STREAM_LOCKS[stream_id] = lock
        return lock


def find_cached_slice(stream_id: int, start_ms: int, end_ms: int) -> ClipSlice | None:
    """Cari file `slice_{s}_{e}.mp4` berukuran > 0 yang mencakup penuh [start_ms, end_ms]."""
    folder = slices_dir(stream_id)
    if not folder.is_dir():
        return None
    matches: list[ClipSlice] = []
    for entry in folder.iterdir():
        if not entry.is_file():
            continue
        m = SLICE_NAME_RE.fullmatch(entry.name)
        if not m:
            continue
        try:
            if entry.stat().st_size <= 0:
                continue
        except OSError:
            continue
        s, e = int(m.group(1)), int(m.group(2))
        if s <= start_ms and e >= end_ms:
            matches.append(ClipSlice(path=entry, start_ms=s, end_ms=e))
    if not matches:
        return None
    return min(matches, key=lambda sl: sl.end_ms - sl.start_ms)


def find_slice_containing(stream_id: int, t_ms: int) -> ClipSlice | None:
    """Cari file potongan lokal yang mencakup titik waktu `t_ms`."""
    return find_cached_slice(stream_id, t_ms, t_ms)


def ensure_clip_slice(
    stream_id: int,
    source_url: str | None,
    start_ms: int,
    end_ms: int,
    *,
    duration_ms: int | None = None,
    pad_ms: int = SLICE_PAD_MS,
    should_cancel: Callable[[], bool] | None = None,
) -> ClipSlice:
    """Pastikan potongan MP4 mencakup [start_ms, end_ms] tersedia di cache; unduh bila perlu."""
    req_start = max(0, int(start_ms))
    req_end = max(req_start + 500, int(end_ms))
    if duration_ms is not None and duration_ms > 0:
        req_end = min(req_end, int(duration_ms))
        req_start = min(req_start, max(0, req_end - 500))

    cached = find_cached_slice(stream_id, req_start, req_end)
    if cached is not None:
        return cached

    with _stream_lock(stream_id):
        cached = find_cached_slice(stream_id, req_start, req_end)
        if cached is not None:
            return cached

        s = max(0, req_start - pad_ms)
        e = req_end + pad_ms
        if duration_ms is not None and duration_ms > 0:
            e = min(int(duration_ms), e)
        e = max(s + 500, e)

        folder = slices_dir(stream_id)
        if get_config().klipin_providers == "fake":
            url = source_url or "https://www.youtube.com/watch?v=fake"
            path = fake_media.download_section(url, folder, s, e, should_cancel=should_cancel)
        else:
            if not source_url:
                raise ytdlp.YtdlpError("URL sumber tidak tersedia untuk mengunduh potongan klip.")
            path = ytdlp.download_section(source_url, folder, s, e, should_cancel=should_cancel)
        return ClipSlice(path=path, start_ms=s, end_ms=e)


def _get_remote_url(stream_id: int, source_url: str, *, force_refresh: bool = False) -> str:
    now = time.monotonic()
    with _LOCKS_GUARD:
        entry = _REMOTE_URL_CACHE.get(stream_id)
        if not force_refresh and entry is not None and now - entry[1] < REMOTE_URL_TTL_S:
            return entry[0]
    url = (
        fake_media.extract_video_stream_url(source_url)
        if get_config().klipin_providers == "fake"
        else ytdlp.extract_video_stream_url(source_url)
    )
    with _LOCKS_GUARD:
        _REMOTE_URL_CACHE[stream_id] = (url, time.monotonic())
    return url


def _ffmpeg_seek_frame(src: str, t_ms: int, width: int, timeout_s: float) -> bytes:
    w = width - width % 2
    res = subprocess.run(
        [
            ffmpeg_bin(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-ss",
            f"{max(0, t_ms) / 1000.0:.3f}",
            "-i",
            src,
            "-frames:v",
            "1",
            "-vf",
            f"scale={w}:-2",
            "-c:v",
            "mjpeg",
            "-q:v",
            "4",
            "-f",
            "image2",
            "pipe:1",
        ],
        capture_output=True,
        timeout=timeout_s,
        check=False,
    )
    if res.returncode != 0 or not res.stdout:
        err = res.stderr.decode(errors="replace")[-300:]
        raise RuntimeError(f"Frame gagal diekstrak: {err}")
    return res.stdout


def remote_frame_jpeg(
    stream_id: int,
    source_url: str | None,
    t_ms: int,
    width: int,
    *,
    timeout_s: float = FRAME_TIMEOUT_S,
) -> bytes:
    """Ambil frame JPEG pada `t_ms` (prioritas: cache disk -> slice lokal -> stream URL)."""
    w = width - width % 2
    cache_file = get_config().klipin_home / "streams" / str(stream_id) / "cache" / f"frame_{t_ms}_{w}.jpg"
    if cache_file.is_file() and cache_file.stat().st_size > 0:
        return cache_file.read_bytes()

    sl = find_slice_containing(stream_id, t_ms)
    if sl is not None:
        raw = _ffmpeg_seek_frame(str(sl.path), max(0, t_ms - sl.start_ms), w, timeout_s)
    else:
        if not source_url:
            raise RuntimeError("URL sumber tidak tersedia untuk membaca frame.")
        media_url = _get_remote_url(stream_id, source_url)
        try:
            raw = _ffmpeg_seek_frame(media_url, t_ms, w, timeout_s)
        except (RuntimeError, subprocess.SubprocessError):
            media_url = _get_remote_url(stream_id, source_url, force_refresh=True)
            raw = _ffmpeg_seek_frame(media_url, t_ms, w, timeout_s)

    cache_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = cache_file.with_suffix(".tmp")
    tmp.write_bytes(raw)
    tmp.replace(cache_file)
    return raw
