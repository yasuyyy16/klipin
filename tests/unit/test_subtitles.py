"""Unit test T-043: pembangun baris subtitle, overrides, ASS, dan SRT."""

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pysubs2
import pytest

from klipin.subtitles.ass import (
    PLAY_RES_X,
    PLAY_RES_Y,
    escape_ass_text,
    ffmpeg_ass_filter,
    hex_to_ass_color,
    to_ass,
)
from klipin.subtitles.ass import format_timestamp as ass_ts
from klipin.subtitles.build import (
    SubtitleLine,
    SubtitleWord,
    build_subtitles,
    group_words,
)
from klipin.subtitles.srt import format_timestamp as srt_ts
from klipin.subtitles.srt import to_srt


@dataclass
class FakeStyle:
    id: int = 2
    name: str = "Highlight Kata"
    is_builtin: int = 1
    mode: str = "word_highlight"
    font_family: str = "Montserrat"
    font_size: int = 68
    primary_color: str = "#FFFFFF"
    highlight_color: str = "#FFD400"
    outline_color: str = "#000000"
    outline_width: int = 4
    uppercase: int = 0
    max_words_per_line: int = 3
    max_chars_per_line: int = 42
    position_pct: int = 70


@dataclass
class FakeClip:
    id: int = 10
    source_stream_id: int = 1
    start_ms: int = 10_000
    end_ms: int = 40_000
    subtitle_style_id: int = 2
    subtitle_language: str = "source"
    subtitle_overrides: Any = field(default=None)
    translated_lines: Any = field(default=None)


def _words(pairs: list[tuple[int, int, str, int, int]]) -> list[tuple[int, SubtitleWord]]:
    return [(seg, SubtitleWord(wid, txt, a, b)) for seg, wid, txt, a, b in pairs]


def test_group_words_respects_max_words_and_chars_in_word_highlight():
    items = _words([
        (1, 1, "satu", 1000, 1200),
        (1, 2, "dua", 1300, 1500),
        (1, 3, "tiga", 1600, 1800),
        (1, 4, "empat", 1900, 2100),
        (1, 5, "superpanjangsekali", 2200, 2500),
        (1, 6, "lagi", 2600, 2800),
    ])
    lines = group_words(items, mode="word_highlight", max_words_per_line=3, max_chars_per_line=20)
    assert [line.text for line in lines] == [
        "satu dua tiga",
        "empat",
        "superpanjangsekali",
        "lagi",
    ]
    assert (lines[0].start_ms, lines[0].end_ms) == (1000, 1800)


def test_group_words_sentence_mode_ignores_word_cap_and_splits_by_chars_and_segment():
    items = _words([
        (1, 1, "ini", 0, 200),
        (1, 2, "kalimat", 250, 500),
        (1, 3, "yang", 550, 700),
        (1, 4, "agak", 750, 900),
        (1, 5, "panjang", 950, 1300),
        (2, 6, "segmen", 2000, 2200),
        (2, 7, "baru", 2250, 2500),
    ])
    lines = group_words(items, mode="sentence", max_words_per_line=3, max_chars_per_line=22)
    assert [line.text for line in lines] == [
        "ini kalimat yang agak",
        "panjang",
        "segmen baru",
    ]


def test_group_words_respects_manual_line_breaks():
    items = _words([
        (1, 10, "halo", 1000, 1200),
        (1, 11, "dunia", 1300, 1500),
        (1, 12, "apa", 1600, 1800),
        (1, 13, "kabar", 1900, 2100),
    ])
    lines = group_words(
        items,
        mode="sentence",
        max_words_per_line=8,
        max_chars_per_line=42,
        line_breaks_after_word_ids={10, 12},
    )
    assert [line.text for line in lines] == ["halo", "dunia apa", "kabar"]


def test_build_subtitles_overrides_and_translated_id(engine):
    from sqlalchemy import text

    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO channels (id, platform, external_id, name) "
                "VALUES (1, 'youtube', 'UC1', 'Ch')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO source_streams (id, channel_id, source_type, platform, source_url, "
                "title, status, duration_ms, detected_language) "
                "VALUES (1, 1, 'vod_url', 'youtube', 'https://youtu.be/x', 'Stream', 'ready', "
                "60000, 'en')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO transcription_chunks (id, source_stream_id, chunk_index, "
                "start_ms, end_ms, status) VALUES (1, 1, 0, 0, 60000, 'done')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO transcript_segments (id, source_stream_id, chunk_id, "
                "start_ms, end_ms, text) VALUES (1, 1, 1, 9000, 15000, 'gua kaget banget bro')"
            )
        )
        for wid, a, b, w in [
            (101, 9500, 10400, "gua"),
            (102, 10500, 11000, "kaget"),
            (103, 11100, 11600, "banget"),
            (104, 11700, 12200, "bro"),
        ]:
            conn.execute(
                text(
                    "INSERT INTO transcript_words (id, source_stream_id, segment_id, "
                    "start_ms, end_ms, word, confidence) VALUES (:i, 1, 1, :a, :b, :w, 0.9)"
                ),
                {"i": wid, "a": a, "b": b, "w": w},
            )

    style = FakeStyle(mode="word_highlight", max_words_per_line=3)
    clip = FakeClip(
        start_ms=10_000,
        end_ms=20_000,
        subtitle_overrides={"words": {"101": "gue", "102": ""}, "line_breaks_after_word_ids": [102]},
    )

    with engine.connect() as conn:
        res = build_subtitles(conn, clip, style)
        # Kata 101 dijepit ke clip.start_ms; kata 102 disembunyikan sambil mempertahankan break ke kata 101.
        assert res.language == "source"
        assert res.mode == "word_highlight"
        assert [line.text for line in res.lines] == ["gue", "banget bro"]
        assert res.lines[0].words[0].start_ms == 10_000
        assert res.lines[1].words[0].word_id == 103

        # BR-008: Bahasa Tampil id memaksa mode sentence memakai translated_lines dan words=[]
        clip_id = FakeClip(
            start_ms=10_000,
            end_ms=20_000,
            subtitle_language="id",
            translated_lines=[
                {"start_ms": 9_500, "end_ms": 11_600, "text": "Gila kaget banget"},
                {"start_ms": 11_700, "end_ms": 12_200, "text": "parah sih"},
            ],
        )
        tr = build_subtitles(conn, clip_id, style)
        assert tr.language == "id"
        assert tr.mode == "sentence"
        assert [(line.start_ms, line.end_ms, line.text, line.words) for line in tr.lines] == [
            (10_000, 11_600, "Gila kaget banget", []),
            (11_700, 12_200, "parah sih", []),
        ]


def test_srt_formatting_and_relative_timestamps():
    lines = [
        SubtitleLine(12_345, 14_500, "baris satu", []),
        SubtitleLine(65_000, 67_123, "baris dua", []),
    ]
    assert srt_ts(3_661_045) == "01:01:01,045"
    assert to_srt([], clip_start_ms=10_000) == ""
    assert to_srt(lines, clip_start_ms=10_000) == (
        "1\n00:00:02,345 --> 00:00:04,500\nbaris satu\n\n"
        "2\n00:00:55,000 --> 00:00:57,123\nbaris dua\n"
    )


def test_ass_helpers_header_position_and_modes():
    assert hex_to_ass_color("#FFD400") == "&H0000D4FF"
    assert hex_to_ass_color("#7C5CFF", inline=True) == "&HFF5C7C&"
    with pytest.raises(ValueError):
        hex_to_ass_color("#123")

    assert ass_ts(12_345) == "0:00:12.34"
    assert escape_ass_text("a {tag}\nb") == r"a \{tag\} b"

    assert ffmpeg_ass_filter(Path("D:/Klipin/sub.ass")) == "ass=filename='D\\:/Klipin/sub.ass'"

    words = [
        SubtitleWord(1, "Halo", 10_000, 10_400),
        SubtitleWord(2, "Dunia", 10_500, 11_100),
    ]
    line = SubtitleLine(10_000, 11_100, "Halo Dunia", words)

    # Highlight Kata: position_pct=70 → y=1344 (di bawah panel cam gaming 35% = 672)
    hl_style = FakeStyle(mode="word_highlight", uppercase=1, position_pct=70)
    ass_hl = to_ass([line], hl_style, clip_start_ms=10_000)
    assert "Script generated by pysubs2" in ass_hl
    parsed = pysubs2.SSAFile.from_string(ass_hl)
    assert len(parsed.events) == 2
    assert f"PlayResX: {PLAY_RES_X}" in ass_hl
    assert f"PlayResY: {PLAY_RES_Y}" in ass_hl
    assert "Style: Default,Montserrat,68,&H00FFFFFF,&H0000D4FF,&H00000000" in ass_hl
    expected_y = round(1920 * 70 / 100)
    assert expected_y == 1344 and expected_y > 672
    assert (
        "Dialogue: 0,0:00:00.00,0:00:00.50,Default,,0,0,0,,{\\an5\\pos(540,1344)}"
        "{\\1c&H00D4FF&}HALO{\\1c&HFFFFFF&} DUNIA"
    ) in ass_hl
    assert (
        "Dialogue: 0,0:00:00.50,0:00:01.10,Default,,0,0,0,,{\\an5\\pos(540,1344)}"
        "{\\1c&HFFFFFF&}HALO {\\1c&H00D4FF&}DUNIA"
    ) in ass_hl

    # Sentence mode: satu event per baris
    sent_style = FakeStyle(mode="sentence", uppercase=0, position_pct=75)
    ass_sent = to_ass([line], sent_style, clip_start_ms=10_000)
    dialogues = [row for row in ass_sent.splitlines() if row.startswith("Dialogue:")]
    assert len(dialogues) == 1
    assert dialogues[0] == (
        "Dialogue: 0,0:00:00.00,0:00:01.10,Default,,0,0,0,,{\\an5\\pos(540,1440)}Halo Dunia"
    )

    # Posisi kustom X/Y per klip (word_highlight dan sentence)
    ass_custom_hl = to_ass([line], hl_style, clip_start_ms=10_000, position_x_pct=25, position_y_pct=30)
    assert "{\\an5\\pos(270,576)}" in ass_custom_hl
    ass_custom_sent = to_ass([line], sent_style, clip_start_ms=10_000, position_x_pct=80, position_y_pct=85)
    assert "{\\an5\\pos(864,1632)}Halo Dunia" in ass_custom_sent
