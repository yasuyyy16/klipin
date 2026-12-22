"""INT-01: yt-dlp untuk cek URL (`inspect`), unduh VOD ≤ 1080p, dan manifest HLS live (FR-001, FR-003).

Chat replay (INT-02) diunduh lewat `download_live_chat`.
"""

import shutil
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import structlog
from yt_dlp import YoutubeDL
from yt_dlp.utils import DownloadCancelled, YoutubeDLError, download_range_func

from klipin.config import get_config
from klipin.worker.process import JobCancelled

log = structlog.get_logger(__name__)

VOD_FORMAT = "bv*[height<=1080]+ba/b[height<=1080]"
AUDIO_FORMAT = "ba[ext=m4a]/ba/b"
REMOTE_FRAME_FORMAT = "bv*[height<=480]/b[height<=480]/bv*/b"
MSG_URL_NOT_SUPPORTED = "URL tidak dikenali. Gunakan link VOD YouTube atau Kick."
MSG_YTDLP_FAILED = "Gagal membaca video. Situs mungkin berubah, coba Perbarui yt-dlp di Pengaturan."
MSG_YTDLP_NETWORK = (
    "Koneksi internet terputus. Coba lagi, unduhan yang sudah berjalan akan dilanjutkan."
)
MSG_YTDLP_AGE_RESTRICTED = (
    "Video ini dibatasi usia oleh YouTube. Pasang cookies.txt di Pengaturan > Sistem lalu coba lagi."
)
MSG_YTDLP_PRIVATE = (
    "Video ini bersifat privat. Pasang cookies.txt dari akun yang punya akses di Pengaturan > Sistem."
)
MSG_YTDLP_AUTH_REQUIRED = (
    "Video ini meminta login atau verifikasi YouTube. Pasang cookies.txt atau coba Perbarui yt-dlp di Pengaturan > Sistem."
)

_HOSTS = {
    "youtube.com": "youtube", "www.youtube.com": "youtube", "m.youtube.com": "youtube",
    "music.youtube.com": "youtube", "youtu.be": "youtube",
    "kick.com": "kick", "www.kick.com": "kick",
}
# extractor_key yt-dlp yang menghasilkan satu video, per platform
_EXTRACTORS = {"youtube": {"Youtube"}, "kick": {"Kick", "KickVOD"}}


class UrlNotSupportedError(Exception):
    """URL bukan video YouTube/Kick (06-api.md `URL_NOT_SUPPORTED`)."""

    def __init__(self) -> None:
        super().__init__(MSG_URL_NOT_SUPPORTED)


def _user_message_for_error(detail: str) -> str:
    """Kelompokkan pesan teknis yt-dlp menjadi pesan aksi yang jelas bagi pengguna."""
    lower = detail.lower()
    if any(k in lower for k in (
        "sign in to confirm your age",
        "age-restricted",
        "inappropriate for some users",
    )):
        return MSG_YTDLP_AGE_RESTRICTED
    if any(k in lower for k in ("private video", "this video is private")):
        return MSG_YTDLP_PRIVATE
    if any(k in lower for k in (
        "sign in to confirm you're not a bot",
        "not a bot",
        "login required",
        "members-only",
        "join this channel",
        "use --cookies",
        "cookies-from-browser",
    )):
        return MSG_YTDLP_AUTH_REQUIRED
    if any(k in lower for k in ("timed out", "getaddrinfo", "connection reset", "connection aborted",
                                "connection refused", "network is unreachable")):
        return MSG_YTDLP_NETWORK
    return MSG_YTDLP_FAILED


class YtdlpError(Exception):
    """yt-dlp gagal (06-api.md `UPSTREAM_ERROR`); `detail` hanya untuk log."""

    def __init__(self, detail: str) -> None:
        super().__init__(_user_message_for_error(detail))
        self.detail = detail


@dataclass(frozen=True)
class InspectResult:
    platform: str
    external_video_id: str
    title: str
    channel_external_id: str | None
    channel_name: str | None
    duration_ms: int | None
    is_live: bool
    live_status: str | None
    has_chat_replay: bool
    estimated_size_bytes: int | None
    webpage_url: str | None
    estimated_audio_bytes: int | None = None


@dataclass(frozen=True)
class DownloadResult:
    path: Path
    width: int | None
    height: int | None
    fps: float | None


def platform_of(url: str) -> str:
    """`youtube` atau `kick` dari host URL; selain itu `UrlNotSupportedError`."""
    try:
        parts = urlsplit(url.strip())
        host = (parts.hostname or "").lower()
    except ValueError:
        raise UrlNotSupportedError from None
    if parts.scheme not in {"http", "https"} or host not in _HOSTS:
        raise UrlNotSupportedError
    return _HOSTS[host]


class _Logger:
    """Teruskan keluaran yt-dlp ke log terstruktur, bukan stdout."""

    def debug(self, msg: str) -> None:
        if not msg.startswith("[debug] "):
            log.debug("yt-dlp", msg=msg)

    def info(self, msg: str) -> None:
        log.debug("yt-dlp", msg=msg)

    def warning(self, msg: str) -> None:
        log.warning("yt-dlp", msg=msg)

    def error(self, msg: str) -> None:
        log.error("yt-dlp", msg=msg)


def cookies_path() -> Path:
    """Lokasi file cookies Netscape opsional di folder kerja Klipin."""
    return get_config().klipin_home / "cookies.txt"


def _js_runtimes() -> dict[str, dict[str, str | None]]:
    """Daftarkan runtime JS (deno/node/bun) yang terpasang agar solver n-challenge YouTube aktif."""
    found: dict[str, dict[str, str | None]] = {}
    for name in ("deno", "node", "bun"):
        exe = shutil.which(name)
        if exe:
            found[name] = {"path": exe}
    return found or {"deno": {}, "node": {}}


def _base_opts() -> dict[str, Any]:
    opts: dict[str, Any] = {
        "format": VOD_FORMAT,
        "format_sort": ["vcodec:h264", "ext:mp4:m4a"],
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        # yt-dlp menghitung semua putus sepanjang unduhan, bukan yang berturut-turut
        "retries": 30,
        "fragment_retries": 30,
        "retry_sleep_functions": {k: lambda n: min(30, 2**n) for k in ("http", "fragment")},
        "concurrent_fragment_downloads": 4,
        "remote_components": ["ejs:github"],
        "js_runtimes": _js_runtimes(),
        "logger": _Logger(),
    }
    ffmpeg = get_config().klipin_ffmpeg_path
    if ffmpeg:
        opts["ffmpeg_location"] = str(ffmpeg)
    cookies = cookies_path()
    if cookies.is_file() and cookies.stat().st_size > 0:
        opts["cookiefile"] = str(cookies)
    return opts


def _estimate_size(info: dict[str, Any]) -> int | None:
    """Jumlah ukuran format terpilih; `None` bila ada yang tidak diketahui (mis. live)."""
    formats = info.get("requested_formats") or ([info] if info.get("format_id") else [])
    duration = info.get("duration")
    total = 0
    for f in formats:
        size = f.get("filesize") or f.get("filesize_approx")
        if not size and f.get("tbr") and duration:
            size = f["tbr"] * 1000 / 8 * duration  # tbr dalam kbit/s
        if not size:
            return None
        total += int(size)
    return total or None


def _estimate_audio_size(info: dict[str, Any], live_status: str | None) -> int | None:
    """Perkiraan ukuran trek audio untuk cek ruang disk Mode Ringan."""
    if live_status == "is_live" or info.get("is_live") is True:
        return None
    duration = info.get("duration")
    for group_key in ("requested_formats", "formats"):
        audio_only = [
            f for f in (info.get(group_key) or ())
            if f.get("vcodec") == "none" and f.get("acodec") not in (None, "none")
        ]
        if audio_only:
            best = max(audio_only, key=lambda f: float(f.get("abr") or f.get("tbr") or 0))
            size = best.get("filesize") or best.get("filesize_approx")
            if not size and (best.get("abr") or best.get("tbr")) and duration:
                size = float(best.get("abr") or best.get("tbr")) * 1000 / 8 * float(duration)
            if size:
                return int(size)
    if duration and float(duration) > 0:
        return round(float(duration) * 16_000)  # cadangan estimasi ~128 kbps
    return None


def result_from_info(info: dict[str, Any], platform: str) -> InspectResult:
    """Ubah info dict yt-dlp menjadi `InspectResult`; tolak playlist/kanal/situs lain."""
    if (info.get("_type") not in {None, "video"} or not info.get("id")
            or info.get("extractor_key") not in _EXTRACTORS[platform]):
        raise UrlNotSupportedError
    live_status = info.get("live_status")
    duration = info.get("duration")
    channel_id = info.get("channel_id") or info.get("uploader_id")
    return InspectResult(
        platform=platform,
        external_video_id=str(info["id"]),
        title=(info.get("title") or str(info["id"]))[:500],
        channel_external_id=str(channel_id) if channel_id else None,
        channel_name=info.get("channel") or info.get("uploader"),
        duration_ms=round(duration * 1000) if duration else None,
        is_live=live_status == "is_live" or info.get("is_live") is True,
        live_status=live_status,
        has_chat_replay="live_chat" in (info.get("subtitles") or {}),
        estimated_size_bytes=_estimate_size(info),
        webpage_url=info.get("webpage_url"),
        estimated_audio_bytes=_estimate_audio_size(info, live_status),
    )


def inspect(url: str, *, ydl_cls: type[YoutubeDL] = YoutubeDL) -> InspectResult:
    """Ambil metadata tanpa mengunduh. Error: `UrlNotSupportedError`, `YtdlpError`."""
    platform = platform_of(url)
    try:
        with ydl_cls({**_base_opts(), "skip_download": True}) as ydl:
            info = ydl.extract_info(url.strip(), download=False)
    except YoutubeDLError as e:
        if "Unsupported URL" in str(e):
            raise UrlNotSupportedError from e
        log.warning("inspect gagal", url=url, error=str(e))
        raise YtdlpError(str(e)) from e
    return result_from_info(info, platform)


def _format_speed(speed_bps: Any) -> str:
    if not isinstance(speed_bps, (int, float)) or speed_bps <= 0:
        return ""
    if speed_bps >= 1024 * 1024:
        return f"{speed_bps / (1024 * 1024):.1f} MB/s"
    return f"{max(1, round(speed_bps / 1024))} KB/s"


def _expected_total_bytes(info: dict[str, Any]) -> int | None:
    formats = info.get("requested_formats") or ()
    if not formats:
        return None
    duration = info.get("duration")
    total = 0
    for f in formats:
        size = f.get("filesize") or f.get("filesize_approx")
        if not size and f.get("tbr") and duration:
            size = float(f["tbr"]) * 1000 / 8 * float(duration)
        if not size or size <= 0:
            return None
        total += int(size)
    return total if total > 0 else None


class _Progress:
    """Hook progres yt-dlp → persen berbobot ukuran byte + kecepatan unduh, plus cek batal."""

    def __init__(
        self,
        on_progress: Callable[[int], None] | None,
        should_cancel: Callable[[], bool] | None,
        on_status: Callable[[int, str], None] | None = None,
    ) -> None:
        self.on_progress = on_progress
        self.should_cancel = should_cancel
        self.on_status = on_status
        self.finished: set[str] = set()
        self.downloaded: dict[str, int] = {}
        self.totals: dict[str, int] = {}
        self.last_pct = -1
        self.last_status_at = 0.0
        self.last_speed = ""

    def hook(self, d: dict[str, Any]) -> None:
        if self.should_cancel and self.should_cancel():
            raise DownloadCancelled("Job dibatalkan")
        info = d.get("info_dict") or {}
        req_formats = info.get("requested_formats") or ()
        n_files = len(req_formats) or 1
        file_key = str(d.get("filename") or d.get("tmpfilename") or info.get("format_id") or "default")
        dl_bytes = int(d.get("downloaded_bytes") or 0)
        tot_bytes = int(d.get("total_bytes") or d.get("total_bytes_estimate") or 0)
        if tot_bytes > 0:
            self.totals[file_key] = max(self.totals.get(file_key, 0), tot_bytes)

        frac = 0.0
        if d["status"] == "finished":
            self.finished.add(file_key)
            final_sz = max(dl_bytes, self.totals.get(file_key, 0))
            if final_sz > 0:
                self.downloaded[file_key] = final_sz
                self.totals[file_key] = final_sz
        elif d["status"] == "downloading":
            if dl_bytes > 0:
                self.downloaded[file_key] = max(self.downloaded.get(file_key, 0), dl_bytes)
            if tot_bytes > 0:
                frac = dl_bytes / tot_bytes
            elif d.get("fragment_count"):
                frac = d.get("fragment_index", 0) / d["fragment_count"]

        expected_total = _expected_total_bytes(info)
        if expected_total and self.downloaded:
            if len(self.finished) >= n_files:
                pct = 100
            else:
                sum_dl = sum(self.downloaded.values())
                pct = int(min(1.0, sum_dl / max(sum_dl, expected_total)) * 100)
        else:
            pct = int(min(len(self.finished) + min(frac, 1.0), n_files) / n_files * 100)

        pct = max(self.last_pct, min(100, pct))
        pct_changed = pct != self.last_pct
        if pct_changed:
            self.last_pct = pct
            if self.on_progress:
                self.on_progress(pct)

        if self.on_status:
            speed_text = _format_speed(d.get("speed"))
            now = time.monotonic()
            if pct_changed or (speed_text != self.last_speed and now - self.last_status_at >= 1.0):
                self.last_speed = speed_text
                self.last_status_at = now
                self.on_status(pct, speed_text)


def download_vod(
    url: str,
    dest_dir: Path,
    *,
    on_progress: Callable[[int], None] | None = None,
    on_status: Callable[[int, str], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
    info: dict[str, Any] | None = None,
    ydl_cls: type[YoutubeDL] = YoutubeDL,
) -> DownloadResult:
    """Unduh VOD ke `{dest_dir}/source.mp4`; file `.part` yang ada dilanjutkan (`continuedl`).

    `info` = info dict yt-dlp yang sudah diekstrak (mis. tersimpan); bila diisi, ekstraksi
    ulang dilewati. Batal (`should_cancel`) → `JobCancelled`; gagal → `YtdlpError`.
    """
    dest_dir.mkdir(parents=True, exist_ok=True)
    progress = _Progress(on_progress, should_cancel, on_status)
    opts = {
        **_base_opts(),
        "outtmpl": {"default": str(dest_dir / "source.%(ext)s")},
        "merge_output_format": "mp4",
        "postprocessors": [{"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}],
        "continuedl": True,
        "progress_hooks": [progress.hook],
    }
    try:
        with ydl_cls(opts) as ydl:
            if info is None:
                result = ydl.extract_info(url, download=True)
            else:
                result = ydl.process_ie_result(dict(info), download=True)
    except DownloadCancelled as e:
        raise JobCancelled from e
    except YoutubeDLError as e:
        log.warning("unduh gagal", url=url, error=str(e))
        raise YtdlpError(str(e)) from e
    downloaded = (result.get("requested_downloads") or [result])[0]
    path = Path(downloaded.get("filepath") or downloaded.get("_filename") or "")
    if path.suffix.lower() != ".mp4" or not path.is_file():
        raise YtdlpError(f"hasil unduhan tidak ditemukan: {path}")
    fps = downloaded.get("fps")
    return DownloadResult(path=path, width=downloaded.get("width"),
                          height=downloaded.get("height"), fps=float(fps) if fps else None)


def download_audio(
    url: str,
    dest_dir: Path,
    *,
    on_progress: Callable[[int], None] | None = None,
    on_status: Callable[[int, str], None] | None = None,
    should_cancel: Callable[[], bool] | None = None,
    ydl_cls: type[YoutubeDL] = YoutubeDL,
) -> DownloadResult:
    """Unduh audio saja untuk Mode Ringan ke `{dest_dir}/source_audio.<ext>`."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    progress = _Progress(on_progress, should_cancel, on_status)
    opts = {
        **_base_opts(),
        "format": AUDIO_FORMAT,
        "outtmpl": {"default": str(dest_dir / "source_audio.%(ext)s")},
        "continuedl": True,
        "progress_hooks": [progress.hook],
    }
    try:
        with ydl_cls(opts) as ydl:
            result = ydl.extract_info(url, download=True)
    except DownloadCancelled as e:
        raise JobCancelled from e
    except YoutubeDLError as e:
        log.warning("unduh audio gagal", url=url, error=str(e))
        raise YtdlpError(str(e)) from e
    downloaded = (result.get("requested_downloads") or [result])[0]
    path = Path(downloaded.get("filepath") or downloaded.get("_filename") or "")
    if not path.is_file():
        candidates = [p for p in dest_dir.glob("source_audio.*") if p.is_file() and p.suffix != ".part"]
        if not candidates:
            raise YtdlpError(f"hasil unduhan audio tidak ditemukan: {path}")
        path = candidates[0]
    return DownloadResult(path=path, width=None, height=None, fps=None)


def extract_video_stream_url(url: str, *, ydl_cls: type[YoutubeDL] = YoutubeDL) -> str:
    """Ambil URL stream video langsung untuk ekstraksi 1 frame jarak jauh (tanpa unduh penuh)."""
    raw = url.strip()
    platform_of(raw)
    opts = {**_base_opts(), "skip_download": True, "format": REMOTE_FRAME_FORMAT}
    try:
        with ydl_cls(opts) as ydl:
            info = ydl.extract_info(raw, download=False)
    except YoutubeDLError as e:
        log.warning("ambil URL video jarak jauh gagal", url=url, error=str(e))
        raise YtdlpError(str(e)) from e
    data = info or {}
    if isinstance(data.get("url"), str) and data.get("vcodec") != "none":
        return data["url"]
    for fmt in data.get("requested_formats") or ():
        if isinstance(fmt.get("url"), str) and fmt.get("vcodec") not in (None, "none"):
            return fmt["url"]
    video_formats = [
        fmt for fmt in (data.get("formats") or ())
        if isinstance(fmt.get("url"), str) and fmt.get("vcodec") not in (None, "none")
    ]
    if video_formats:
        chosen = min(
            video_formats,
            key=lambda f: (0 if (f.get("height") or 9999) <= 480 else 1, -(f.get("height") or 0)),
        )
        return str(chosen["url"])
    raise YtdlpError("URL stream video jarak jauh tidak ditemukan pada metadata yt-dlp.")


def _cleanup_slice_temps(dest_dir: Path, prefix: str) -> None:
    for tmp in dest_dir.glob(f"{prefix}*"):
        tmp.unlink(missing_ok=True)


def download_section(
    url: str,
    dest_dir: Path,
    start_ms: int,
    end_ms: int,
    *,
    should_cancel: Callable[[], bool] | None = None,
    ydl_cls: type[YoutubeDL] = YoutubeDL,
) -> Path:
    """Unduh hanya potongan video [start_ms, end_ms] menjadi `{dest_dir}/slice_{start_ms}_{end_ms}.mp4`."""
    dest_dir.mkdir(parents=True, exist_ok=True)
    final_path = dest_dir / f"slice_{start_ms}_{end_ms}.mp4"
    tmp_prefix = f".tmp_slice_{start_ms}_{end_ms}"
    progress = _Progress(None, should_cancel)
    opts = {
        **_base_opts(),
        "outtmpl": {"default": str(dest_dir / f"{tmp_prefix}.%(ext)s")},
        "merge_output_format": "mp4",
        "postprocessors": [{"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}],
        "download_ranges": download_range_func(None, [(start_ms / 1000.0, end_ms / 1000.0)]),
        "force_keyframes_at_cuts": True,
        "overwrites": True,
        "nopart": True,
        "progress_hooks": [progress.hook],
    }
    try:
        with ydl_cls(opts) as ydl:
            result = ydl.extract_info(url, download=True)
    except DownloadCancelled as e:
        _cleanup_slice_temps(dest_dir, tmp_prefix)
        raise JobCancelled from e
    except YoutubeDLError as e:
        _cleanup_slice_temps(dest_dir, tmp_prefix)
        log.warning("unduh potongan gagal", url=url, start_ms=start_ms, end_ms=end_ms, error=str(e))
        raise YtdlpError(str(e)) from e

    downloaded = (result.get("requested_downloads") or [result])[0]
    src = Path(downloaded.get("filepath") or downloaded.get("_filename") or "")
    mp4_tmp = dest_dir / f"{tmp_prefix}.mp4"
    if not src.is_file() and mp4_tmp.is_file():
        src = mp4_tmp
    if not src.is_file() or src.stat().st_size <= 0:
        _cleanup_slice_temps(dest_dir, tmp_prefix)
        raise YtdlpError(f"hasil unduhan potongan tidak ditemukan: {src}")
    src.replace(final_path)
    _cleanup_slice_temps(dest_dir, tmp_prefix)
    return final_path


def download_live_chat(
    url: str,
    dest_dir: Path,
    *,
    should_cancel: Callable[[], bool] | None = None,
    ydl_cls: type[YoutubeDL] = YoutubeDL,
) -> Path | None:
    """INT-02: unduh chat replay YouTube (`live_chat`, JSON-lines) ke `{dest_dir}/chat.json`.

    `None` bila video tidak punya chat replay. Batal → `JobCancelled`; gagal → `YtdlpError`.
    """
    dest_dir.mkdir(parents=True, exist_ok=True)
    progress = _Progress(None, should_cancel)
    opts = {
        **_base_opts(),
        "skip_download": True,
        "writesubtitles": True,
        "subtitleslangs": ["live_chat"],
        "outtmpl": {"default": str(dest_dir / "chat.%(ext)s")},
        "progress_hooks": [progress.hook],
    }
    try:
        with ydl_cls(opts) as ydl:
            info = ydl.extract_info(url, download=True)
    except DownloadCancelled as e:
        raise JobCancelled from e
    except YoutubeDLError as e:
        raise YtdlpError(str(e)) from e
    sub = (info.get("requested_subtitles") or {}).get("live_chat")
    if not sub or not sub.get("filepath") or not Path(sub["filepath"]).is_file():
        return None
    target = dest_dir / "chat.json"
    Path(sub["filepath"]).replace(target)
    return target


def _pick_hls_url(info: dict[str, Any]) -> str | None:
    """Ambil URL manifest HLS (m3u8) dari info dict yt-dlp."""
    for candidate in (info.get("manifest_url"), info.get("url")):
        if isinstance(candidate, str) and ".m3u8" in candidate:
            return candidate
    for group_key in ("requested_formats", "formats"):
        for fmt in info.get(group_key) or ():
            proto = str(fmt.get("protocol") or "")
            candidate = fmt.get("manifest_url") or fmt.get("url")
            if isinstance(candidate, str) and ("m3u8" in proto or ".m3u8" in candidate):
                return candidate
    fallback = info.get("manifest_url") or info.get("url")
    return str(fallback) if fallback else None


def extract_live_manifest_url(url: str, *, ydl_cls: type[YoutubeDL] = YoutubeDL) -> str:
    """INT-01: ambil URL manifest HLS (.m3u8) terbaru untuk stream live YouTube/Kick."""
    raw = url.strip()
    parts = urlsplit(raw)
    if (parts.hostname in {"127.0.0.1", "localhost"} or parts.scheme == "file") and ".m3u8" in parts.path:
        return raw
    platform_of(raw)
    opts = {**_base_opts(), "skip_download": True, "format": "b[height<=1080]/bv*[height<=1080]+ba/b"}
    try:
        with ydl_cls(opts) as ydl:
            info = ydl.extract_info(raw, download=False)
    except YoutubeDLError as e:
        log.warning("ambil manifest live gagal", url=url, error=str(e))
        raise YtdlpError(str(e)) from e
    manifest_url = _pick_hls_url(info or {})
    if not manifest_url:
        raise YtdlpError("Manifest HLS live tidak ditemukan pada metadata yt-dlp.")
    return manifest_url
