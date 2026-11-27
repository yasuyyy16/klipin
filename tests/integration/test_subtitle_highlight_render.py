"""Highlight Kata seperti yang benar-benar dirender libass (FR-017): hanya kata aktif yang kuning."""

import subprocess

import numpy as np
import pytest

from klipin.media.probe import ffmpeg_bin
from klipin.subtitles.ass import MARGIN_X, default_fonts_dir, ffmpeg_ass_filter, to_ass
from klipin.subtitles.build import SubtitleLine, SubtitleWord

WIDTH, HEIGHT = 1080, 1920
STYLE = {
    "mode": "word_highlight", "font_family": "Montserrat", "font_size": 68,
    "primary_color": "#FFFFFF", "highlight_color": "#FFD400", "outline_color": "#000000",
    "outline_width": 4, "uppercase": 0, "position_pct": 70,
}
WORDS = ["Ada", "polisi", "yang"]


def _frame(ass_path, at_s: float) -> np.ndarray:
    graph = ffmpeg_ass_filter(ass_path, default_fonts_dir())
    raw = subprocess.run(
        [ffmpeg_bin(), "-hide_banner", "-loglevel", "error",
         "-f", "lavfi", "-i", f"color=c=black:s={WIDTH}x{HEIGHT}:r=100:d=2",
         "-vf", graph, "-ss", f"{at_s}", "-frames:v", "1",
         "-f", "rawvideo", "-pix_fmt", "rgb24", "-"],
        capture_output=True, check=True, timeout=60,
    ).stdout
    return np.frombuffer(raw, dtype=np.uint8).reshape(HEIGHT, WIDTH, 3)


@pytest.mark.parametrize("active", range(len(WORDS)))
def test_only_the_spoken_word_is_highlighted(tmp_path, active):
    words = [SubtitleWord(i + 1, w, i * 500, (i + 1) * 500) for i, w in enumerate(WORDS)]
    line = SubtitleLine(0, len(words) * 500, " ".join(WORDS), words)
    ass_path = tmp_path / "sub.ass"
    ass_path.write_text(to_ass([line], STYLE), encoding="utf-8")

    frame = _frame(ass_path, active * 0.5 + 0.25)
    red, green, blue = (frame[..., n].astype(int) for n in range(3))
    yellow = (red > 200) & (green > 160) & (blue < 80)
    white = (red > 200) & (green > 200) & (blue > 200)
    yellow_x = np.flatnonzero(yellow.any(axis=0))
    white_x = np.flatnonzero(white.any(axis=0))
    assert yellow_x.size and white_x.size

    left, right = yellow_x[0], yellow_x[-1]
    # Satu kata kuning: tidak ada huruf putih di tengahnya, dan kata lain tetap putih
    # di sisi yang memang punya kata lain.
    assert not np.any((white_x > left) & (white_x < right))
    assert np.any(white_x < left) == (active > 0)
    assert np.any(white_x > right) == (active < len(WORDS) - 1)


def test_long_line_wraps_inside_margins(tmp_path):
    # Baris panjang dibungkus di dalam margin kiri-kanan, sama seperti pratinjau, bukan terpotong
    # di tepi video.
    text = "INI KALIMAT SUBTITLE PANJANG SEKALI EMPAT PULUH"
    line = SubtitleLine(0, 2000, text, [])
    ass_path = tmp_path / "sub.ass"
    ass_path.write_text(to_ass([line], {**STYLE, "mode": "sentence"}), encoding="utf-8")

    frame = _frame(ass_path, 1.0)
    white = (frame[..., 0] > 200) & (frame[..., 1] > 200) & (frame[..., 2] > 200)
    cols = np.flatnonzero(white.any(axis=0))
    rows = np.flatnonzero(white.any(axis=1))
    assert cols.size
    assert cols[0] >= MARGIN_X - 8 and cols[-1] <= WIDTH - MARGIN_X + 8
    # dua baris teks: ada celah baris kosong di antara piksel putih paling atas & bawah
    gaps = np.diff(rows)
    assert np.count_nonzero(gaps > 5) == 1
