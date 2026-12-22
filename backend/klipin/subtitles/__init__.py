"""Subtitles domain: pembangun baris subtitle, format ASS, dan SRT (FR-016, FR-017)."""

from klipin.subtitles.ass import (
    FONTS_DIR,
    PLAY_RES_X,
    PLAY_RES_Y,
    default_fonts_dir,
    ffmpeg_ass_filter,
    hex_to_ass_color,
    to_ass,
)
from klipin.subtitles.build import (
    ClipSubtitles,
    SubtitleLine,
    SubtitleWord,
    build_source_lines,
    build_subtitles,
    group_words,
)
from klipin.subtitles.check import check_clip
from klipin.subtitles.srt import to_srt
from klipin.subtitles.translate import translate_clip

__all__ = [
    "FONTS_DIR",
    "PLAY_RES_X",
    "PLAY_RES_Y",
    "ClipSubtitles",
    "SubtitleLine",
    "SubtitleWord",
    "build_source_lines",
    "build_subtitles",
    "check_clip",
    "default_fonts_dir",
    "ffmpeg_ass_filter",
    "group_words",
    "hex_to_ass_color",
    "to_ass",
    "to_srt",
    "translate_clip",
]
