"""Subtitles domain: pembangun baris subtitle, format ASS, dan SRT (FR-016, FR-017)."""

from klipin.subtitles.ass import (
    PLAY_RES_X,
    PLAY_RES_Y,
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
from klipin.subtitles.srt import to_srt
from klipin.subtitles.translate import translate_clip

__all__ = [
    "PLAY_RES_X",
    "PLAY_RES_Y",
    "ClipSubtitles",
    "SubtitleLine",
    "SubtitleWord",
    "build_source_lines",
    "build_subtitles",
    "ffmpeg_ass_filter",
    "group_words",
    "hex_to_ass_color",
    "to_ass",
    "to_srt",
    "translate_clip",
]
