"""Pembangun struktur baris subtitle Klip dari Kata Transkrip dan terjemahan (FR-016, BR-008, BR-011)."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy import Connection, text


class StyleLike(Protocol):
    mode: str
    max_words_per_line: int
    max_chars_per_line: int


class ClipLike(Protocol):
    id: int
    source_stream_id: int
    start_ms: int
    end_ms: int
    subtitle_style_id: int
    subtitle_language: str
    subtitle_overrides: Any
    translated_lines: Any


@dataclass(frozen=True)
class SubtitleWord:
    word_id: int
    text: str
    start_ms: int
    end_ms: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "word_id": self.word_id,
            "text": self.text,
            "start_ms": self.start_ms,
            "end_ms": self.end_ms,
        }


@dataclass(frozen=True)
class SubtitleLine:
    start_ms: int
    end_ms: int
    text: str
    words: list[SubtitleWord]

    def to_dict(self) -> dict[str, Any]:
        return {
            "start_ms": self.start_ms,
            "end_ms": self.end_ms,
            "text": self.text,
            "words": [w.to_dict() for w in self.words],
        }


@dataclass(frozen=True)
class ClipSubtitles:
    language: str
    mode: str
    lines: list[SubtitleLine]

    def to_dict(self) -> dict[str, Any]:
        return {
            "language": self.language,
            "mode": self.mode,
            "lines": [line.to_dict() for line in self.lines],
        }


def _load_style(conn: Connection, style_id: int) -> Mapping[str, Any]:
    row = conn.execute(
        text(
            "SELECT id, name, is_builtin, mode, font_family, font_size, primary_color, "
            "highlight_color, outline_color, outline_width, uppercase, max_words_per_line, "
            "max_chars_per_line, position_pct FROM subtitle_styles WHERE id = :id"
        ),
        {"id": style_id},
    ).mappings().first()
    if row is None:
        raise ValueError(f"Gaya Subtitle tidak ditemukan: {style_id}")
    return row


def _style_attr(style: StyleLike | Mapping[str, Any], key: str) -> Any:
    return style[key] if isinstance(style, Mapping) else getattr(style, key)


def group_words(
    items: Sequence[tuple[int, SubtitleWord]],
    *,
    mode: str,
    max_words_per_line: int,
    max_chars_per_line: int,
    line_breaks_after_word_ids: set[int] | None = None,
) -> list[SubtitleLine]:
    """Kelompokkan kata menjadi baris sesuai mode, batas kata/karakter, segmen, dan pemisah manual."""
    breaks = line_breaks_after_word_ids or set()
    max_words = max(1, max_words_per_line)
    max_chars = max(1, max_chars_per_line)

    lines: list[SubtitleLine] = []
    cur_words: list[SubtitleWord] = []
    cur_seg: int | None = None
    cur_chars = 0

    def flush() -> None:
        nonlocal cur_words, cur_seg, cur_chars
        if not cur_words:
            return
        lines.append(
            SubtitleLine(
                start_ms=cur_words[0].start_ms,
                end_ms=cur_words[-1].end_ms,
                text=" ".join(w.text for w in cur_words),
                words=cur_words,
            )
        )
        cur_words = []
        cur_seg = None
        cur_chars = 0

    for seg_id, word in items:
        if not word.text:
            continue
        if cur_words:
            prev_word = cur_words[-1]
            break_manual = prev_word.word_id in breaks
            break_seg = seg_id != cur_seg
            break_words = mode == "word_highlight" and len(cur_words) >= max_words
            next_chars = cur_chars + 1 + len(word.text)
            break_chars = next_chars > max_chars
            if break_manual or break_seg or break_words or break_chars:
                flush()
        if cur_words:
            cur_chars += 1 + len(word.text)
        else:
            cur_chars = len(word.text)
            cur_seg = seg_id
        cur_words.append(word)

    flush()
    return lines


def _apply_overrides(
    rows: Sequence[tuple[int, int, int, int, str]],
    clip_start_ms: int,
    clip_end_ms: int,
    overrides: Mapping[str, Any] | None,
) -> tuple[list[tuple[int, SubtitleWord]], set[int]]:
    raw_words = (overrides or {}).get("words") or {}
    word_map = {str(k): str(v) for k, v in raw_words.items()}
    raw_breaks = (overrides or {}).get("line_breaks_after_word_ids") or []
    break_ids = {int(x) for x in raw_breaks}

    visible: list[tuple[int, SubtitleWord]] = []
    effective_breaks: set[int] = set()

    for wid, seg_id, w_start_raw, w_end_raw, raw_word in rows:
        key = str(wid)
        text_val = word_map[key].strip() if key in word_map else raw_word.strip()
        if not text_val:
            # Kata disembunyikan: pindahkan pemisah baris ke kata terlihat sebelumnya agar tetap putus.
            if wid in break_ids and visible:
                effective_breaks.add(visible[-1][1].word_id)
            continue

        start_ms = max(clip_start_ms, int(w_start_raw))
        end_ms = max(start_ms + 1, min(clip_end_ms, int(w_end_raw)))
        visible.append((int(seg_id), SubtitleWord(int(wid), text_val, start_ms, end_ms)))
        if wid in break_ids:
            effective_breaks.add(int(wid))

    return visible, effective_breaks


def build_source_lines(
    conn: Connection,
    clip: ClipLike,
    style: StyleLike | Mapping[str, Any],
    *,
    mode: str | None = None,
) -> list[SubtitleLine]:
    """Bangun baris subtitle bahasa asli dari `transcript_words` + `clips.subtitle_overrides`."""
    rows = conn.execute(
        text(
            "SELECT id, segment_id, start_ms, end_ms, word FROM transcript_words "
            "WHERE source_stream_id = :s AND end_ms > :a AND start_ms < :b "
            "ORDER BY start_ms, id"
        ),
        {"s": clip.source_stream_id, "a": clip.start_ms, "b": clip.end_ms},
    ).all()
    if not rows:
        return []

    visible, effective_breaks = _apply_overrides(
        rows, clip.start_ms, clip.end_ms, clip.subtitle_overrides
    )
    if not visible:
        return []

    effective_mode = mode or str(_style_attr(style, "mode"))
    return group_words(
        visible,
        mode=effective_mode,
        max_words_per_line=int(_style_attr(style, "max_words_per_line")),
        max_chars_per_line=int(_style_attr(style, "max_chars_per_line")),
        line_breaks_after_word_ids=effective_breaks,
    )


def _build_translated_lines(clip: ClipLike) -> list[SubtitleLine]:
    raw_lines = clip.translated_lines
    if not raw_lines:
        return []
    out: list[SubtitleLine] = []
    for item in raw_lines:
        start_raw = int(item["start_ms"])
        end_raw = int(item["end_ms"])
        if end_raw <= clip.start_ms or start_raw >= clip.end_ms:
            continue
        text_val = str(item["text"]).strip()
        if not text_val:
            continue
        start_ms = max(clip.start_ms, start_raw)
        end_ms = max(start_ms + 1, min(clip.end_ms, end_raw))
        out.append(SubtitleLine(start_ms=start_ms, end_ms=end_ms, text=text_val, words=[]))
    return out


def build_subtitles(
    conn: Connection,
    clip: ClipLike,
    style: StyleLike | Mapping[str, Any] | None = None,
) -> ClipSubtitles:
    """Bangun subtitle lengkap Klip sesuai bahasa tampil dan Gaya Subtitle (FR-016, BR-008)."""
    resolved_style = style if style is not None else _load_style(conn, clip.subtitle_style_id)
    language = clip.subtitle_language or "source"
    if language == "id":
        return ClipSubtitles(
            language="id",
            mode="sentence",
            lines=_build_translated_lines(clip),
        )
    effective_mode = str(_style_attr(resolved_style, "mode"))
    return ClipSubtitles(
        language="source",
        mode=effective_mode,
        lines=build_source_lines(conn, clip, resolved_style, mode=effective_mode),
    )
