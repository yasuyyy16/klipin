"""Pengambil media palsu untuk `KLIPIN_PROVIDERS=fake` (uji UI/E2E tanpa jaringan).

Semua URL YouTube/Kick yang sah dijawab dari `tests/fixtures/ytdlp/*.json`: ID video diambil
dari URL, URL yang mengandung "live" dianggap sedang live, durasi 30 detik. Unduhan menyalin
`gaming_facecam_30s.mp4` + `live_chat_spike.jsonl` ke folder Stream Sumber.
"""

import hashlib
import json
import shutil
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from klipin.config import ROOT_DIR, get_config
from klipin.media import ytdlp
from klipin.media.probe import ffmpeg_bin
from klipin.worker.process import JobCancelled

FIXTURES = ROOT_DIR / "tests" / "fixtures"
VIDEO = FIXTURES / "gaming_facecam_30s.mp4"
CHAT = FIXTURES / "live_chat_spike.jsonl"
DURATION_S = 30
STEPS = 10
STEP_S = 0.2  # unduhan palsu ±2 detik agar progres terlihat di UI
LIVE_MANIFEST_URL: str | None = None


def _fixture(name: str) -> Path:
    path = FIXTURES / name
    if not path.is_file():
        raise RuntimeError(f"Fixture mode fake tidak ditemukan: {path}")
    return path


def video_id(url: str) -> str:
    parts = urlsplit(url.strip())
    if v := parse_qs(parts.query).get("v"):
        return v[0]
    segments = [s for s in parts.path.split("/") if s]
    if segments:
        return segments[-1]
    return hashlib.sha1(url.encode()).hexdigest()[:11]


def inspect(url: str) -> ytdlp.InspectResult:
    platform = ytdlp.platform_of(url)
    live = "live" in url.lower()
    name = "youtube_live.json" if live else (
        "kick_vod.json" if platform == "kick" else "youtube_vod_chat.json")
    info = json.loads(_fixture(f"ytdlp/{name}").read_text(encoding="utf-8"))
    info.pop("requested_formats", None)
    info.update({
        "id": video_id(url), "webpage_url": url.strip(),
        "extractor_key": ("Kick" if live else "KickVOD") if platform == "kick" else "Youtube",
        "duration": None if live else DURATION_S,
        "filesize": None if live else _fixture(VIDEO.name).stat().st_size,
    })
    return ytdlp.result_from_info(info, platform)


def _check(should_cancel: Callable[[], bool] | None) -> None:
    if should_cancel and should_cancel():
        raise JobCancelled


def download_vod(url: str, dest_dir: Path, *,
                 on_progress: Callable[[int], None] | None = None,
                 should_cancel: Callable[[], bool] | None = None,
                 **_: object) -> ytdlp.DownloadResult:
    dest_dir.mkdir(parents=True, exist_ok=True)
    for step in range(STEPS):
        _check(should_cancel)
        if on_progress:
            on_progress(step * 100 // STEPS)
        time.sleep(STEP_S)
    _check(should_cancel)
    target = dest_dir / "source.mp4"
    shutil.copyfile(_fixture(VIDEO.name), target)
    if on_progress:
        on_progress(100)
    return ytdlp.DownloadResult(path=target, width=960, height=540, fps=30.0)


def download_audio(
    url: str,
    dest_dir: Path,
    *,
    on_progress: Callable[[int], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
    **_: object,
) -> ytdlp.DownloadResult:
    """Mode `fake` audio saja: ekstrak `source_audio.m4a` dari fixture video."""
    _check(should_cancel)
    dest_dir.mkdir(parents=True, exist_ok=True)
    if on_progress:
        on_progress(20)
    target = dest_dir / "source_audio.m4a"
    tmp = dest_dir / ".tmp_source_audio.m4a"
    res = subprocess.run(
        [
            ffmpeg_bin(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(_fixture(VIDEO.name)),
            "-vn",
            "-c:a",
            "aac",
            str(tmp),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0 or not tmp.is_file():
        tmp.unlink(missing_ok=True)
        raise ytdlp.YtdlpError(f"Gagal mengekstrak audio palsu: {res.stderr[-300:]}")
    tmp.replace(target)
    if on_progress:
        on_progress(100)
    return ytdlp.DownloadResult(path=target, width=None, height=None, fps=None)


def extract_video_stream_url(url: str) -> str:
    """Mode `fake`: arahkan pembacaan frame jarak jauh ke fixture lokal."""
    ytdlp.platform_of(url)
    return str(_fixture(VIDEO.name))


def download_section(
    url: str,
    dest_dir: Path,
    start_ms: int,
    end_ms: int,
    *,
    should_cancel: Callable[[], bool] | None = None,
    **_: object,
) -> Path:
    """Mode `fake`: potong segmen [start_ms, end_ms] dari fixture video."""
    _check(should_cancel)
    dest_dir.mkdir(parents=True, exist_ok=True)
    final_path = dest_dir / f"slice_{start_ms}_{end_ms}.mp4"
    tmp_path = dest_dir / f".tmp_slice_{start_ms}_{end_ms}.mp4"
    duration_s = max(0.5, (end_ms - start_ms) / 1000.0)
    res = subprocess.run(
        [
            ffmpeg_bin(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            f"{start_ms / 1000.0:.3f}",
            "-t",
            f"{duration_s:.3f}",
            "-i",
            str(_fixture(VIDEO.name)),
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-c:a",
            "aac",
            str(tmp_path),
        ],
        capture_output=True,
        text=True,
        check=False,
    )
    if res.returncode != 0 or not tmp_path.is_file():
        tmp_path.unlink(missing_ok=True)
        raise ytdlp.YtdlpError(f"Gagal memotong fixture slice: {res.stderr[-300:]}")
    tmp_path.replace(final_path)
    return final_path


def download_live_chat(url: str, dest_dir: Path, *,
                       should_cancel: Callable[[], bool] | None = None,
                       **_: object) -> Path | None:
    _check(should_cancel)
    dest_dir.mkdir(parents=True, exist_ok=True)
    return Path(shutil.copyfile(_fixture(CHAT.name), dest_dir / "chat.json"))


def extract_live_manifest_url(url: str) -> str:
    """Kembalikan URL manifest HLS uji (server lokal jika diatur, atau fixture HLS lokal)."""
    if LIVE_MANIFEST_URL:
        return LIVE_MANIFEST_URL
    raw = url.strip()
    if ".m3u8" in urlsplit(raw).path:
        return raw
    hls_dir = get_config().klipin_home / "_fake_hls"
    playlist = hls_dir / "live.m3u8"
    if not playlist.is_file():
        hls_dir.mkdir(parents=True, exist_ok=True)
        src = _fixture(VIDEO.name)
        res = subprocess.run(
            [ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(src),
             "-c:v", "libx264", "-preset", "ultrafast", "-g", "30", "-c:a", "copy",
             "-f", "hls", "-hls_time", "10", "-hls_list_size", "0", str(playlist)],
            capture_output=True, text=True, check=False,
        )
        if res.returncode != 0 or not playlist.is_file():
            raise ytdlp.YtdlpError(f"Gagal menyiapkan HLS palsu: {res.stderr[-300:]}")
    return playlist.as_uri()
