"""Handler Job `record_live`: rekam stream live HLS ke segmen .ts lalu gabung ke MP4 (FR-003, NFR-011)."""

import json
import math
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import structlog
from sqlalchemy import Engine, text

from klipin import app_settings
from klipin.config import get_config
from klipin.db.models import utcnow
from klipin.media import fake as fake_media
from klipin.media import probe, ytdlp
from klipin.worker.context import JobContext
from klipin.worker.handlers import register
from klipin.worker.pipeline import create_job

log = structlog.get_logger(__name__)

DEFAULT_SEGMENT_S = 10
MANIFEST_REFRESH_S = 3 * 3600
RECONNECT_TIMEOUT_S = 60.0
POLL_INTERVAL_S = 0.25
HTTP_TIMEOUT_S = 5.0
SEGMENT_PATTERN = re.compile(r"^[0-9]{6}\.ts$")
MSG_NO_SEGMENTS = "Tidak ada segmen live yang berhasil direkam."
MSG_RECONNECT_EXHAUSTED = "Rekaman berhenti: koneksi terputus > 60 detik. Segmen yang ada sedang diproses."


@dataclass(frozen=True)
class PlaylistState:
    segments: list[tuple[str, float]]
    ended: bool
    media_url: str


def segments_dir_for(stream_id: int) -> Path:
    return get_config().klipin_home / "streams" / str(stream_id) / "segments"


def _live_segment_seconds(engine: Engine) -> int:
    with engine.connect() as conn:
        raw = conn.execute(text("SELECT value FROM settings WHERE key = 'live_segment_seconds'")).scalar()
    if raw is None:
        return DEFAULT_SEGMENT_S
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
        return max(1, int(parsed))
    except (TypeError, ValueError):
        return DEFAULT_SEGMENT_S


def due_blocks(recorded_ms: int, block_ms: int, queued: int) -> list[tuple[int, int]]:
    """Blok analisis live (FR-013) yang sudah selesai direkam dan belum diantrekan."""
    return [(i * block_ms, (i + 1) * block_ms) for i in range(queued, recorded_ms // block_ms)]


def enqueue_live_blocks(ctx: JobContext, recorded_ms: int, queued: int) -> int:
    """Antrekan Job ringan `transcribe` per blok selesai; kembalikan jumlah blok yang sudah antre."""
    with ctx.engine.begin() as conn:
        block_ms = max(1, int(app_settings.value(conn, "live_block_minutes", 5) or 5)) * 60_000
        blocks = due_blocks(recorded_ms, block_ms, queued)
        for start_ms, end_ms in blocks:
            # Ringan: record_live memakai slot berat selama rekaman berjalan.
            create_job(conn, "transcribe", ctx.source_stream_id, scope_start_ms=start_ms,
                       scope_end_ms=end_ms, is_heavy=0, checkpoint=json.dumps({"live_block": True}))
    if blocks:
        ctx.log(f"Analisis live: {len(blocks)} blok baru diantrekan")
    return queued + len(blocks)


def _load_stop_state(ctx: JobContext) -> bool:
    with ctx.engine.connect() as conn:
        row = conn.execute(
            text("SELECT status, checkpoint FROM jobs WHERE id = :id"),
            {"id": ctx.id},
        ).first()
    if row is None:
        return True
    status, raw_cp = row
    if status != "running":
        return True
    if not raw_cp:
        return False
    try:
        cp = json.loads(raw_cp) if isinstance(raw_cp, str) else dict(raw_cp)
    except (TypeError, ValueError):
        return False
    return bool(cp.get("stop_requested"))


def _read_text(url: str, timeout: float) -> str:
    with urllib.request.urlopen(url, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="replace")


def _pick_variant_url(lines: list[str], base_url: str) -> str | None:
    best: tuple[int, str] | None = None
    best_bw = -1
    for i, line in enumerate(lines):
        if not line.startswith("#EXT-X-STREAM-INF:"):
            continue
        bw_match = re.search(r"BANDWIDTH=(\d+)", line)
        res_match = re.search(r"RESOLUTION=\d+x(\d+)", line)
        bw = int(bw_match.group(1)) if bw_match else 0
        height = int(res_match.group(1)) if res_match else 0
        if height > 1080 and best is not None:
            continue
        j = i + 1
        while j < len(lines) and (not lines[j].strip() or lines[j].strip().startswith("#")):
            j += 1
        if j < len(lines) and (bw >= best_bw or best is None):
            best_bw = bw
            best = (bw, urllib.parse.urljoin(base_url, lines[j].strip()))
    return best[1] if best else None


def _parse_media_playlist(body: str, base_url: str) -> PlaylistState:
    lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
    ended = any(ln == "#EXT-X-ENDLIST" for ln in lines)
    segments: list[tuple[str, float]] = []
    cur_dur = 0.0
    for line in lines:
        if line.startswith("#EXTINF:"):
            raw_dur = line[len("#EXTINF:") :].split(",", 1)[0].strip()
            try:
                cur_dur = max(0.1, float(raw_dur))
            except ValueError:
                cur_dur = float(DEFAULT_SEGMENT_S)
        elif not line.startswith("#"):
            seg_url = urllib.parse.urljoin(base_url, line)
            segments.append((seg_url, cur_dur if cur_dur > 0 else float(DEFAULT_SEGMENT_S)))
            cur_dur = 0.0
    return PlaylistState(segments=segments, ended=ended, media_url=base_url)


def _fetch_playlist(manifest_url: str, timeout: float = HTTP_TIMEOUT_S) -> PlaylistState:
    body = _read_text(manifest_url, timeout)
    lines = [ln.strip() for ln in body.splitlines() if ln.strip()]
    if any(ln.startswith("#EXT-X-STREAM-INF:") for ln in lines):
        variant = _pick_variant_url(lines, manifest_url)
        if not variant:
            raise RuntimeError("Playlist master HLS tidak memiliki varian stream.")
        body = _read_text(variant, timeout)
        return _parse_media_playlist(body, variant)
    return _parse_media_playlist(body, manifest_url)


def _to_ffmpeg_uri(seg_url: str) -> str:
    parts = urllib.parse.urlsplit(seg_url)
    if parts.scheme == "file":
        return Path(urllib.request.url2pathname(parts.path)).as_posix()
    return seg_url


def _write_local_live_m3u8(
    segments_dir: Path,
    recorded_segments: list[tuple[str, float]],
    target_dur_s: int,
    *,
    ended: bool = False,
) -> None:
    max_dur = max([target_dur_s, *(math.ceil(d) for _, d in recorded_segments)], default=target_dur_s)
    lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:3",
        f"#EXT-X-TARGETDURATION:{max(1, max_dur)}",
        "#EXT-X-MEDIA-SEQUENCE:0",
        "#EXT-X-PLAYLIST-TYPE:EVENT",
    ]
    for seg_name, dur_s in recorded_segments:
        lines.append(f"#EXTINF:{dur_s:.3f},")
        lines.append(seg_name)
    if ended:
        lines.append("#EXT-X-ENDLIST")
    tmp = segments_dir / "_live.m3u8.tmp"
    tmp.write_text("\n".join(lines) + "\n", encoding="utf-8")
    tmp.replace(segments_dir / "live.m3u8")


def _record_batch(
    ctx: JobContext,
    segments_dir: Path,
    seg_idx: int,
    batch: list[tuple[str, float]],
) -> tuple[str, int, float]:
    total_dur = sum(d for _, d in batch)
    target = segments_dir / f"{seg_idx:06d}.ts"
    tmp_ts = segments_dir / "_tmp.ts"
    chunk_m3u8 = segments_dir / "_chunk.m3u8"
    err_path = segments_dir / "_ffmpeg.err"

    chunk_lines = [
        "#EXTM3U",
        "#EXT-X-VERSION:3",
        f"#EXT-X-TARGETDURATION:{max(1, math.ceil(total_dur))}",
    ]
    for seg_url, dur_s in batch:
        chunk_lines.append(f"#EXTINF:{dur_s:.6f},")
        chunk_lines.append(_to_ffmpeg_uri(seg_url))
    chunk_lines.append("#EXT-X-ENDLIST")
    chunk_m3u8.write_text("\n".join(chunk_lines) + "\n", encoding="utf-8")

    try:
        with err_path.open("wb") as err_file:
            rc = ctx.run(
                [
                    probe.ffmpeg_bin(),
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-protocol_whitelist",
                    "file,http,https,tcp,tls,crypto",
                    "-i",
                    str(chunk_m3u8),
                    "-c",
                    "copy",
                    "-f",
                    "mpegts",
                    str(tmp_ts),
                ],
                stderr=err_file,
            )
    finally:
        chunk_m3u8.unlink(missing_ok=True)

    err_text = err_path.read_text(encoding="utf-8", errors="replace").strip() if err_path.is_file() else ""
    err_path.unlink(missing_ok=True)
    if rc != 0 or not tmp_ts.is_file() or tmp_ts.stat().st_size == 0:
        tmp_ts.unlink(missing_ok=True)
        raise RuntimeError(err_text[:400] or f"FFmpeg keluar dengan kode {rc}")

    tmp_ts.replace(target)
    try:
        dur_ms = probe.duration_ms(target)
        dur_s = dur_ms / 1000.0
    except (ValueError, OSError):
        dur_s = total_dur
        dur_ms = max(1, round(total_dur * 1000))
    return target.name, dur_ms, dur_s


def _save_state(
    ctx: JobContext,
    *,
    last_segment: int,
    recorded_ms: int,
    gaps_ms: list[list[int]],
    last_gap: bool,
    ended: bool,
    seen_urls: list[str] | None = None,
    blocks_queued: int | None = None,
) -> None:
    payload: dict[str, object] = {
        "blocks_queued": ctx.checkpoint.get("blocks_queued", 0) if blocks_queued is None else blocks_queued,
        "last_segment": last_segment,
        "recorded_ms": recorded_ms,
        "gaps_ms": gaps_ms,
        "last_gap": last_gap,
        "ended": ended,
        "stop_requested": _load_stop_state(ctx),
    }
    if seen_urls is not None:
        payload["seen_urls"] = seen_urls[-200:]
    ctx.save_checkpoint(payload)


def _update_stream_duration(ctx: JobContext, recorded_ms: int) -> None:
    with ctx.engine.begin() as conn:
        conn.execute(
            text("UPDATE source_streams SET duration_ms = :d, updated_at = :now WHERE id = :s"),
            {"d": recorded_ms, "now": utcnow(), "s": ctx.source_stream_id},
        )


def _attempt_reconnect(
    ctx: JobContext,
    source_url: str,
    extract_manifest: Callable[[str], str],
    reconnect_timeout_s: float,
    poll_interval_s: float,
    *,
    last_segment: int,
    recorded_ms: int,
    gaps_ms: list[list[int]],
) -> tuple[str | None, float]:
    outage_start = time.monotonic()
    gap_start_ms = recorded_ms
    ctx.log("Koneksi live terputus, mencoba menyambung ulang...")
    while time.monotonic() - outage_start < reconnect_timeout_s:
        ctx.check_cancelled()
        if _load_stop_state(ctx):
            return None, time.monotonic()
        try:
            manifest_url = extract_manifest(source_url)
            _fetch_playlist(manifest_url, timeout=min(HTTP_TIMEOUT_S, 2.0))
        except (OSError, ValueError, RuntimeError, ytdlp.YtdlpError):
            if ctx.cancel_event.wait(min(poll_interval_s, 0.5)):
                ctx.check_cancelled()
            continue

        now = time.monotonic()
        outage_ms = max(1, round((now - outage_start) * 1000))
        gaps_ms.append([gap_start_ms, gap_start_ms + outage_ms])
        _save_state(
            ctx,
            last_segment=last_segment,
            recorded_ms=recorded_ms,
            gaps_ms=gaps_ms,
            last_gap=True,
            ended=False,
        )
        ctx.log(
            f"Koneksi live pulih setelah {outage_ms} ms "
            f"(celah {gap_start_ms}..{gap_start_ms + outage_ms} ms)."
        )
        return manifest_url, now

    return None, time.monotonic()


def _recover_existing_segments(segments_dir: Path, last_segment: int) -> list[tuple[str, float]]:
    recovered: list[tuple[str, float]] = []
    if last_segment < 0:
        return recovered
    for idx in range(last_segment + 1):
        seg = segments_dir / f"{idx:06d}.ts"
        if not seg.is_file() or seg.stat().st_size == 0:
            continue
        try:
            dur_s = probe.duration_ms(seg) / 1000.0
        except (ValueError, OSError):
            dur_s = float(DEFAULT_SEGMENT_S)
        recovered.append((seg.name, dur_s))
    return recovered


def _merge_and_cleanup(
    ctx: JobContext,
    stream_dir: Path,
    segments_dir: Path,
    recorded_segments: list[tuple[str, float]],
    *,
    seg_s: int,
    last_segment: int,
    recorded_ms: int,
    gaps_ms: list[list[int]],
) -> None:
    if not recorded_segments:
        ts_files = sorted(f.name for f in segments_dir.iterdir() if SEGMENT_PATTERN.fullmatch(f.name))
        if not ts_files:
            raise RuntimeError(MSG_NO_SEGMENTS)
        recorded_segments = [(name, float(seg_s)) for name in ts_files]

    _write_local_live_m3u8(segments_dir, recorded_segments, seg_s, ended=True)
    list_file = segments_dir / "list.txt"
    list_file.write_text(
        "".join(f"file '{name}'\n" for name, _ in recorded_segments),
        encoding="utf-8",
    )

    out_mp4 = stream_dir / "source.mp4"
    tmp_mp4 = stream_dir / f".source.tmp_{ctx.id}.mp4"
    err_path = segments_dir / "_concat.err"
    with err_path.open("wb") as err_file:
        rc = ctx.run(
            [
                probe.ffmpeg_bin(),
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "concat",
                "-safe",
                "0",
                "-i",
                str(list_file),
                "-c",
                "copy",
                str(tmp_mp4),
            ],
            stderr=err_file,
        )
    err_msg = err_path.read_text(encoding="utf-8", errors="replace").strip() if err_path.is_file() else ""
    if rc != 0 or not tmp_mp4.is_file() or tmp_mp4.stat().st_size == 0:
        tmp_mp4.unlink(missing_ok=True)
        raise RuntimeError(err_msg[:400] or f"Penggabungan segmen gagal dengan kode {rc}")

    tmp_mp4.replace(out_mp4)
    try:
        info = probe.probe_video(out_mp4)
    except ValueError:
        info = probe.VideoInfo(duration_ms=recorded_ms or None, width=None, height=None, fps=None)

    final_duration_ms = info.duration_ms or recorded_ms
    with ctx.engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE source_streams SET video_path = :p, video_width = :w, video_height = :h, "
                "video_fps = :f, duration_ms = :d, updated_at = :now WHERE id = :s"
            ),
            {
                "p": str(out_mp4),
                "w": info.width,
                "h": info.height,
                "f": info.fps,
                "d": final_duration_ms,
                "now": utcnow(),
                "s": ctx.source_stream_id,
            },
        )

    # NFR-011: hapus seluruh segmen sementara setelah source.mp4 diverifikasi.
    for entry in segments_dir.iterdir():
        if entry.is_file():
            entry.unlink(missing_ok=True)

    _save_state(
        ctx,
        last_segment=last_segment,
        recorded_ms=final_duration_ms,
        gaps_ms=gaps_ms,
        last_gap=False,
        ended=True,
    )
    ctx.progress(100, "Selesai")


def run(
    ctx: JobContext,
    *,
    extract_manifest: Callable[[str], str] | None = None,
    reconnect_timeout_s: float = RECONNECT_TIMEOUT_S,
    poll_interval_s: float = POLL_INTERVAL_S,
) -> None:
    if extract_manifest is None:
        extract_manifest = (
            fake_media.extract_live_manifest_url
            if get_config().klipin_providers == "fake"
            else ytdlp.extract_live_manifest_url
        )

    with ctx.engine.begin() as conn:
        source_url, live_analysis = conn.execute(
            text("SELECT source_url, live_analysis_enabled FROM source_streams WHERE id = :s"),
            {"s": ctx.source_stream_id},
        ).one()
        conn.execute(
            text(
                "UPDATE source_streams SET status = 'recording', "
                "live_started_at = COALESCE(live_started_at, :now), updated_at = :now WHERE id = :s"
            ),
            {"now": utcnow(), "s": ctx.source_stream_id},
        )

    seg_s = _live_segment_seconds(ctx.engine)
    stream_dir = get_config().klipin_home / "streams" / str(ctx.source_stream_id)
    segments_dir = stream_dir / "segments"
    segments_dir.mkdir(parents=True, exist_ok=True)

    last_segment = int(ctx.checkpoint.get("last_segment", -1))
    recorded_ms = int(ctx.checkpoint.get("recorded_ms", 0))
    gaps_ms = [list(g) for g in ctx.checkpoint.get("gaps_ms", [])]
    pending_gap = bool(ctx.checkpoint.get("last_gap", False))
    recorded_segments = _recover_existing_segments(segments_dir, last_segment)
    blocks_queued = int(ctx.checkpoint.get("blocks_queued", 0))

    ctx.progress(0, "Mengambil manifest live")
    try:
        manifest_url = extract_manifest(source_url)
    except ytdlp.YtdlpError as e:
        ctx.log(f"yt-dlp: {e.detail[:500]}")
        raise
    manifest_fetched_at = time.monotonic()

    seen_list = [str(u) for u in ctx.checkpoint.get("seen_urls", [])]
    seen_urls: set[str] = set(seen_list)
    pending: list[tuple[str, float]] = []
    pending_urls: set[str] = set()
    threshold_s = seg_s * 0.85

    while True:
        ctx.check_cancelled()
        stop_now = _load_stop_state(ctx)
        if stop_now and last_segment >= 0:
            break

        if time.monotonic() - manifest_fetched_at >= MANIFEST_REFRESH_S:
            try:
                manifest_url = extract_manifest(source_url)
                manifest_fetched_at = time.monotonic()
            except ytdlp.YtdlpError as e:
                log.warning("refresh manifest live gagal", stream_id=ctx.source_stream_id, error=e.detail)

        try:
            playlist = _fetch_playlist(manifest_url)
            for seg_url, dur_s in playlist.segments:
                if seg_url not in seen_urls and seg_url not in pending_urls:
                    pending.append((seg_url, dur_s))
                    pending_urls.add(seg_url)

            flushed_any = False
            while pending:
                stop_now = _load_stop_state(ctx)
                if stop_now and last_segment >= 0:
                    break
                batch: list[tuple[str, float]] = []
                acc_s = 0.0
                for item in pending:
                    batch.append(item)
                    acc_s += item[1]
                    if acc_s >= threshold_s:
                        break
                can_flush = acc_s >= threshold_s or (playlist.ended and len(batch) == len(pending))
                if not can_flush:
                    break

                next_idx = last_segment + 1
                seg_name, seg_dur_ms, seg_dur_s = _record_batch(ctx, segments_dir, next_idx, batch)
                del pending[: len(batch)]
                for seg_url, _ in batch:
                    pending_urls.discard(seg_url)
                    seen_urls.add(seg_url)
                    seen_list.append(seg_url)

                last_segment = next_idx
                recorded_ms += seg_dur_ms
                recorded_segments.append((seg_name, seg_dur_s))
                _write_local_live_m3u8(segments_dir, recorded_segments, seg_s, ended=False)
                _update_stream_duration(ctx, recorded_ms)
                if live_analysis:
                    blocks_queued = enqueue_live_blocks(ctx, recorded_ms, blocks_queued)
                _save_state(
                    ctx,
                    last_segment=last_segment,
                    recorded_ms=recorded_ms,
                    gaps_ms=gaps_ms,
                    last_gap=pending_gap,
                    ended=False,
                    seen_urls=seen_list,
                    blocks_queued=blocks_queued,
                )
                pending_gap = False
                flushed_any = True
                ctx.progress(min(95, (last_segment + 1) * 5), f"Merekam segmen #{last_segment + 1}")
                if _load_stop_state(ctx):
                    break

            if _load_stop_state(ctx) and last_segment >= 0:
                break
            if playlist.ended and not pending:
                break
            if not flushed_any and ctx.cancel_event.wait(poll_interval_s):
                ctx.check_cancelled()

        except (OSError, ValueError, RuntimeError, urllib.error.URLError, ytdlp.YtdlpError) as exc:
            if _load_stop_state(ctx) and last_segment >= 0:
                break
            ctx.log(f"Gangguan membaca stream live: {str(exc)[:300]}")
            new_manifest, fetched_at = _attempt_reconnect(
                ctx,
                source_url,
                extract_manifest,
                reconnect_timeout_s,
                poll_interval_s,
                last_segment=last_segment,
                recorded_ms=recorded_ms,
                gaps_ms=gaps_ms,
            )
            if new_manifest is None:
                if _load_stop_state(ctx) and last_segment >= 0:
                    break
                if last_segment >= 0:
                    ctx.log(MSG_RECONNECT_EXHAUSTED)
                    break
                raise RuntimeError("Rekaman gagal: koneksi terputus lebih dari 60 detik.") from exc
            manifest_url = new_manifest
            manifest_fetched_at = fetched_at
            pending_gap = True

    ctx.progress(98, "Menggabungkan segmen live")
    _merge_and_cleanup(
        ctx,
        stream_dir,
        segments_dir,
        recorded_segments,
        seg_s=seg_s,
        last_segment=last_segment,
        recorded_ms=recorded_ms,
        gaps_ms=gaps_ms,
    )


@register("record_live")
def handle(ctx: JobContext) -> None:
    run(ctx)
