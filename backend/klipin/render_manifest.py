"""Manifest Render & deteksi perlu render ulang dari SHA-256 input kanonik (FR-018, 05-database.md §6.3)."""

from __future__ import annotations

import functools
import hashlib
import importlib.metadata
import json
import subprocess
from pathlib import Path
from typing import Any

from sqlalchemy import Connection, text

from klipin import assets, cuts, layouts
from klipin.config import get_config
from klipin.media.probe import ffmpeg_bin

ENCODER_SETTINGS = {
    "video_codec": "libx264",
    "preset": "veryfast",
    "audio_codec": "aac",
}


def canonical_json(data: Any) -> str:
    return json.dumps(data, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def sha256_json(data: Any) -> str | None:
    if data is None:
        return None
    return hashlib.sha256(canonical_json(data).encode("utf-8")).hexdigest()


def _parse_json(raw: Any) -> Any:
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except ValueError:
            return None
    return raw


@functools.lru_cache(maxsize=1)
def _klipin_version() -> str:
    try:
        return importlib.metadata.version("klipin")
    except importlib.metadata.PackageNotFoundError:
        return "0.1.0"


@functools.lru_cache(maxsize=1)
def ffmpeg_version_string() -> str:
    try:
        res = subprocess.run(
            [ffmpeg_bin(), "-version"],
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        first = (res.stdout or "").splitlines()[0] if res.stdout else ""
    except (OSError, RuntimeError, subprocess.SubprocessError):
        return "unknown"
    parts = first.split()
    if len(parts) >= 3 and parts[0].lower() == "ffmpeg" and parts[1].lower() == "version":
        return parts[2]
    return first[:80] or "unknown"


def _source_info(stream: Any) -> dict[str, Any]:
    raw_path = stream["video_path"]
    relpath: str | None = None
    size_bytes: int | None = None
    if raw_path and not stream["source_deleted_at"]:
        video = Path(str(raw_path))
        home = get_config().klipin_home
        try:
            relpath = video.resolve().relative_to(home.resolve()).as_posix()
        except ValueError:
            relpath = f"streams/{int(stream['id'])}/{video.name}"
        if video.is_file():
            size_bytes = video.stat().st_size
    return {
        "source_stream_id": int(stream["id"]),
        "file_relpath": relpath,
        "size_bytes": size_bytes,
    }


def build_inputs(conn: Connection, clip_id: int) -> dict[str, Any]:
    """Susun objek kanonik `inputs` Manifest Render dari status DB saat ini."""
    clip = conn.execute(text("SELECT * FROM clips WHERE id = :id"), {"id": clip_id}).mappings().one()
    stream = conn.execute(
        text("SELECT * FROM source_streams WHERE id = :id"),
        {"id": clip["source_stream_id"]},
    ).mappings().one()
    preset = conn.execute(
        text("SELECT * FROM layout_presets WHERE id = :id"),
        {"id": clip["layout_preset_id"]},
    ).mappings().one()
    style = conn.execute(
        text("SELECT * FROM subtitle_styles WHERE id = :id"),
        {"id": clip["subtitle_style_id"]},
    ).mappings().one()

    preset_params = _parse_json(preset["params"]) or {}
    reg_source, reg_items = layouts.effective_regions(conn, clip_id)
    if str(preset["code"]) in ("center_crop", "irl") or not reg_items:
        cam_region = None
    else:
        cam_region = {
            "source": reg_source,
            "items": [
                {
                    "role": str(r["role"]),
                    "x": round(float(r["x"]), 6),
                    "y": round(float(r["y"]), 6),
                    "w": round(float(r["w"]), 6),
                    "h": round(float(r["h"]), 6),
                }
                for r in reg_items
            ],
        }

    overrides = _parse_json(clip["subtitle_overrides"])
    translated = _parse_json(clip["translated_lines"])
    edit = assets.edit_inputs(conn, clip_id, int(clip["source_volume_pct"]))
    joined = cuts.merge(cuts.of(clip["start_ms"], clip["end_ms"], _parse_json(clip["segments"])))
    # hanya Klip 16:9: hash Klip 9:16 tetap sama dengan sebelum FR-031
    frame = ({"aspect_ratio": "16:9", "frame_crop": _parse_json(clip["frame_crop"])}
             if clip["aspect_ratio"] == "16:9" else None)
    return {
        **({"frame": frame} if frame else {}),
        **({"edit": edit} if edit else {}),
        **({"cuts": cuts.stored(joined)} if len(joined) > 1 else {}),
        "source": _source_info(stream),
        "range_ms": [int(clip["start_ms"]), int(clip["end_ms"])],
        "layout_preset": {
            "id": int(preset["id"]),
            "code": str(preset["code"]),
            "params": preset_params,
        },
        "cam_region": cam_region,
        "subtitle_style": {
            "id": int(style["id"]),
            "name": str(style["name"]),
            "mode": str(style["mode"]),
            "font_family": str(style["font_family"]),
            "font_size": int(style["font_size"]),
            "primary_color": str(style["primary_color"]),
            "highlight_color": str(style["highlight_color"]),
            "outline_color": str(style["outline_color"]),
            "outline_width": int(style["outline_width"]),
            "uppercase": bool(style["uppercase"]),
            "max_words_per_line": int(style["max_words_per_line"]),
            "max_chars_per_line": int(style["max_chars_per_line"]),
            "position_pct": int(style["position_pct"]),
        },
        "subtitle_language": str(clip["subtitle_language"]),
        "subtitle_overrides_sha256": sha256_json(overrides),
        "translated_lines_sha256": sha256_json(translated),
        "transcript_sha256": _transcript_sha256(conn, clip),
    }


def _transcript_sha256(conn: Connection, clip: Any) -> str | None:
    """Hash Kata Transkrip di rentang Klip (kueri sama dengan `subtitles.build_source_lines`)."""
    rows = conn.execute(
        text(
            "SELECT id, segment_id, start_ms, end_ms, word FROM transcript_words "
            "WHERE source_stream_id = :s AND end_ms > :a AND start_ms < :b "
            "ORDER BY start_ms, id"
        ),
        {"s": clip["source_stream_id"], "a": clip["start_ms"], "b": clip["end_ms"]},
    ).all()
    return sha256_json([list(r) for r in rows]) if rows else None


def build_manifest(
    conn: Connection,
    clip_id: int,
    *,
    rendered_at: str,
    duration_ms: int,
    width: int = 1080,
    height: int = 1920,
    fps: int = 30,
) -> dict[str, Any]:
    """Bangun dokumen JSON Manifest Render (05-database.md §6.3)."""
    inputs = build_inputs(conn, clip_id)
    input_hash = sha256_json(inputs)
    return {
        "manifest_version": 1,
        "klipin_version": _klipin_version(),
        "rendered_at": rendered_at,
        "input_hash": input_hash,
        "inputs": inputs,
        "output": {
            "width": width,
            "height": height,
            "fps": fps,
            "duration_ms": duration_ms,
            "ffmpeg_version": ffmpeg_version_string(),
            "encoder_settings": dict(ENCODER_SETTINGS),
        },
    }


def is_rerender_needed(conn: Connection | None, clip: Any) -> bool:
    """True jika Klip punya output dan bukan `rendered` atau hash input berubah (FR-018)."""
    if not clip.output_video_path:
        return False
    if clip.status != "rendered":
        return True
    manifest = _parse_json(clip.render_manifest)
    if not isinstance(manifest, dict) or not manifest.get("input_hash"):
        return False
    if conn is None:
        return False
    deleted = conn.execute(
        text("SELECT source_deleted_at FROM source_streams WHERE id = :id"),
        {"id": clip.source_stream_id},
    ).scalar()
    if deleted:
        return False
    current = build_inputs(conn, int(clip.id))
    stored = manifest.get("inputs")
    if isinstance(stored, dict) and "transcript_sha256" not in stored:
        # Manifest sebelum K-80 tidak memuat transkrip: jangan tandai render ulang karena itu saja
        current.pop("transcript_sha256", None)
    return sha256_json(current) != manifest["input_hash"]
