"""Alat QA visual CLI: buat kontak sheet & pratinjau 360x640 dari Klip rendered (T-063, FR-017, FR-018)."""

from __future__ import annotations

import json
import math
import subprocess
import tempfile
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from sqlalchemy import Connection, Engine, text

from klipin import subtitles
from klipin.media.probe import duration_ms as probe_duration_ms
from klipin.media.probe import ffmpeg_bin, probe_video

MOBILE_W = 360
MOBILE_H = 640
TILE_W = 270
TILE_H = 480
TRANSITION_OFFSET_MS = 100
DEDUPE_WINDOW_MS = 40
DEFAULT_SWITCH_HOLD_MS = 1500


class QaSheetError(Exception):
    """Error yang ditampilkan ke pengguna bila QA kontak sheet tidak bisa dibuat."""


@dataclass(frozen=True)
class QaSheetResult:
    clip_id: int
    contact_sheet_path: Path
    mobile_path: Path
    timestamps_ms: list[int]


def _parse_json(raw: Any) -> Any:
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except ValueError:
            return None
    return raw


def _dedupe_timestamps(raw_ms: list[int], max_ms: int) -> list[int]:
    clamped = sorted({max(0, min(max_ms, int(t))) for t in raw_ms})
    kept: list[int] = []
    for ts in clamped:
        if not kept or ts - kept[-1] >= DEDUPE_WINDOW_MS:
            kept.append(ts)
    return kept or [0]


def _podcast_switch_times_ms(
    conn: Connection,
    clip: Mapping[str, Any],
    preset: Mapping[str, Any],
) -> list[int]:
    if str(preset["code"]) != "podcast":
        return []
    params = _parse_json(preset.get("params")) or {}
    hold_ms = int(params.get("switch_hold_ms", DEFAULT_SWITCH_HOLD_MS))
    start_ms = int(clip["start_ms"])
    end_ms = int(clip["end_ms"])
    rows = conn.execute(
        text(
            "SELECT start_ms, end_ms, speaker FROM transcript_segments "
            "WHERE source_stream_id = :s AND end_ms > :a AND start_ms < :b ORDER BY start_ms, id"
        ),
        {"s": clip["source_stream_id"], "a": start_ms, "b": end_ms},
    ).all()

    switches: list[int] = []
    active_speaker: str | None = None
    last_switch_ms = -hold_ms
    for seg_start, _, speaker in rows:
        if not speaker:
            continue
        rel_ms = max(0, int(seg_start) - start_ms)
        if active_speaker is None:
            active_speaker = str(speaker)
            switches.append(rel_ms)
            continue
        if str(speaker) != active_speaker and rel_ms - last_switch_ms >= hold_ms:
            active_speaker = str(speaker)
            last_switch_ms = rel_ms
            switches.append(rel_ms)
    return switches


def collect_qa_timestamps_ms(
    conn: Connection,
    clip: Mapping[str, Any],
    style: Mapping[str, Any],
    preset: Mapping[str, Any],
    video_duration_ms: int | None = None,
) -> tuple[list[int], int]:
    """Kumpulkan stempel waktu (1 fps + +/-100 ms tiap pergantian subtitle & crop/layout)."""
    clip_dur_ms = max(1, int(clip["end_ms"]) - int(clip["start_ms"]))
    dur_ms = video_duration_ms if video_duration_ms and video_duration_ms > 0 else clip_dur_ms
    max_seek_ms = max(0, dur_ms - 50)

    # 1 frame per detik di sepanjang klip
    points: list[int] = list(range(0, dur_ms, 1000))

    # Frame +-100 ms di sekitar tiap pergantian baris subtitle
    clip_ns = SimpleNamespace(**clip)
    built = subtitles.build_subtitles(conn, clip_ns, style)
    first_sub_mid_ms: int | None = None
    for line in built.lines:
        rel_start = int(line.start_ms) - int(clip["start_ms"])
        rel_end = int(line.end_ms) - int(clip["start_ms"])
        if first_sub_mid_ms is None and rel_end > 0 and rel_start < dur_ms:
            clamped_s = max(0, rel_start)
            clamped_e = min(dur_ms, rel_end)
            if clamped_e > clamped_s:
                first_sub_mid_ms = (clamped_s + clamped_e) // 2
        points.extend(
            [
                rel_start - TRANSITION_OFFSET_MS,
                rel_start + TRANSITION_OFFSET_MS,
                rel_end - TRANSITION_OFFSET_MS,
                rel_end + TRANSITION_OFFSET_MS,
            ]
        )

    # Frame +-100 ms di sekitar pergantian pembicara / crop layout
    for switch_ms in _podcast_switch_times_ms(conn, clip, preset):
        points.extend([switch_ms - TRANSITION_OFFSET_MS, switch_ms + TRANSITION_OFFSET_MS])

    mobile_ts = first_sub_mid_ms if first_sub_mid_ms is not None else min(max_seek_ms, dur_ms // 2)
    mobile_ts = max(0, min(max_seek_ms, mobile_ts))
    return _dedupe_timestamps(points, max_seek_ms), mobile_ts


def _run_ffmpeg(args: list[str]) -> None:
    res = subprocess.run(args, capture_output=True, text=True, timeout=120, check=False)
    if res.returncode != 0:
        msg = (res.stderr or "").strip().splitlines()
        detail = msg[-1] if msg else f"FFmpeg keluar dengan kode {res.returncode}"
        raise QaSheetError(f"Gagal membuat gambar QA kontak sheet: {detail[:300]}")


def _write_contact_sheet(video: Path, timestamps_ms: list[int], dest_png: Path,
                         tile: tuple[int, int] = (TILE_W, TILE_H)) -> None:
    ff = ffmpeg_bin()
    cols = min(6, max(1, len(timestamps_ms)))
    rows = math.ceil(len(timestamps_ms) / cols)
    tmp_out = dest_png.with_name(f".{dest_png.name}.tmp.png")
    with tempfile.TemporaryDirectory() as tmp_dir:
        tmp_path = Path(tmp_dir)
        for idx, ts_ms in enumerate(timestamps_ms):
            frame_png = tmp_path / f"frame_{idx:04d}.png"
            _run_ffmpeg(
                [
                    ff,
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-ss",
                    f"{ts_ms / 1000:.3f}",
                    "-i",
                    str(video),
                    "-frames:v",
                    "1",
                    "-vf",
                    f"scale={tile[0]}:{tile[1]}:flags=lanczos",
                    str(frame_png),
                ]
            )
        _run_ffmpeg(
            [
                ff,
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-framerate",
                "1",
                "-i",
                str(tmp_path / "frame_%04d.png"),
                "-vf",
                f"tile={cols}x{rows}",
                "-frames:v",
                "1",
                str(tmp_out),
            ]
        )
    if not tmp_out.is_file() or tmp_out.stat().st_size == 0:
        tmp_out.unlink(missing_ok=True)
        raise QaSheetError("File kontak sheet gagal dibuat.")
    tmp_out.replace(dest_png)


def _write_mobile_preview(video: Path, ts_ms: int, dest_png: Path,
                          size: tuple[int, int] = (MOBILE_W, MOBILE_H)) -> None:
    width, height = size
    tmp_out = dest_png.with_name(f".{dest_png.name}.tmp.png")
    _run_ffmpeg(
        [
            ffmpeg_bin(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-ss",
            f"{ts_ms / 1000:.3f}",
            "-i",
            str(video),
            "-frames:v",
            "1",
            "-vf",
            f"scale={width}:{height}:flags=lanczos",
            str(tmp_out),
        ]
    )
    if not tmp_out.is_file() or tmp_out.stat().st_size == 0:
        tmp_out.unlink(missing_ok=True)
        raise QaSheetError(f"File pratinjau ukuran HP {width}x{height} gagal dibuat.")
    info = probe_video(tmp_out)
    if info.width != width or info.height != height:
        tmp_out.unlink(missing_ok=True)
        raise QaSheetError(f"Ukuran gambar pratinjau HP tidak sesuai {width}x{height}.")
    tmp_out.replace(dest_png)


def generate_qa_sheets(engine: Engine, home: Path, clip_id: int) -> QaSheetResult:
    """Bangun gambar kontak sheet dan versi 360x640 di `{KLIPIN_HOME}/qa/` untuk Klip `rendered`."""
    with engine.connect() as conn:
        row = conn.execute(text("SELECT * FROM clips WHERE id = :id"), {"id": clip_id}).mappings().first()
        if row is None:
            raise QaSheetError(f"Klip #{clip_id} tidak ditemukan.")
        clip = dict(row)
        clip["subtitle_overrides"] = _parse_json(clip.get("subtitle_overrides"))
        clip["translated_lines"] = _parse_json(clip.get("translated_lines"))

        out_path = Path(str(clip["output_video_path"])) if clip.get("output_video_path") else None
        if clip["status"] != "rendered" or out_path is None or not out_path.is_file():
            raise QaSheetError(
                f"Klip #{clip_id} belum dirender (status: {clip['status']}). "
                "Render klip dulu sebelum menjalankan qa-sheet."
            )

        style = dict(
            conn.execute(
                text("SELECT * FROM subtitle_styles WHERE id = :id"),
                {"id": clip["subtitle_style_id"]},
            ).mappings().one()
        )
        preset = dict(
            conn.execute(
                text("SELECT * FROM layout_presets WHERE id = :id"),
                {"id": clip["layout_preset_id"]},
            ).mappings().one()
        )

        try:
            video_dur_ms = probe_duration_ms(out_path)
        except (ValueError, RuntimeError, OSError):
            video_dur_ms = None

        timestamps_ms, mobile_ts_ms = collect_qa_timestamps_ms(
            conn, clip, style, preset, video_duration_ms=video_dur_ms
        )

    qa_dir = home / "qa"
    qa_dir.mkdir(parents=True, exist_ok=True)
    sheet_path = qa_dir / f"clip_{clip_id}_contact_sheet.png"
    # Klip 16:9 (FR-031): ukuran pratinjau HP & ubin diputar
    landscape = clip.get("aspect_ratio") == "16:9"
    mobile = (MOBILE_H, MOBILE_W) if landscape else (MOBILE_W, MOBILE_H)
    tile = (TILE_H, TILE_W) if landscape else (TILE_W, TILE_H)
    mobile_path = qa_dir / f"clip_{clip_id}_mobile_{mobile[0]}x{mobile[1]}.png"

    _write_contact_sheet(out_path, timestamps_ms, sheet_path, tile)
    _write_mobile_preview(out_path, mobile_ts_ms, mobile_path, mobile)
    return QaSheetResult(
        clip_id=clip_id,
        contact_sheet_path=sheet_path,
        mobile_path=mobile_path,
        timestamps_ms=timestamps_ms,
    )
