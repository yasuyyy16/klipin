"""Volume video sumber (LUFS, ITU-R BS.1770) dan penguatan menuju target (keputusan #102)."""

import json
import math
import subprocess
from pathlib import Path

from klipin.media.probe import ffmpeg_bin

TARGET_LUFS = -14.0  # acuan normalisasi YouTube dan TikTok
MAX_BOOST_DB = 12.0  # lebih dari ini yang terdengar cuma desis
SILENT_LUFS = -50.0
# 0,841 = -1,5 dBFS: sisa ruang untuk puncak yang naik sedikit setelah dikodekan ke AAC
LIMITER = "alimiter=limit=0.841:level=false"


def gain_db(video: Path, start_ms: int, end_ms: int) -> float | None:
    """Penguatan (dB) agar rentang ini setara target; None bila tanpa audio, hening, atau gagal."""
    out = subprocess.run(
        [ffmpeg_bin(), "-hide_banner", "-nostats", "-ss", f"{start_ms / 1000:.3f}",
         "-t", f"{(end_ms - start_ms) / 1000:.3f}", "-i", str(video), "-map", "0:a:0",
         "-af", "loudnorm=print_format=json", "-f", "null", "-"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=300,
        check=False)
    if out.returncode != 0:
        return None
    try:
        measured = float(json.loads(out.stderr[out.stderr.rindex("{"):out.stderr.rindex("}") + 1])
                         ["input_i"])
    except (ValueError, KeyError):
        return None
    if not math.isfinite(measured) or measured < SILENT_LUFS:
        return None
    return round(min(MAX_BOOST_DB, TARGET_LUFS - measured), 2)
