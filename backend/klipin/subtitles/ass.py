"""Generator file Advanced SubStation Alpha (.ass) untuk render FFmpeg libass (FR-017, ADR-005)."""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from klipin.config import ROOT_DIR
from klipin.subtitles.build import ClipLike, StyleLike, SubtitleLine

PLAY_RES_X = 1080
PLAY_RES_Y = 1920
FONTS_DIR = ROOT_DIR / "fonts"


def default_fonts_dir() -> Path | None:
    """Kembalikan folder `fonts/` bawaan jika tersedia."""
    return FONTS_DIR if FONTS_DIR.is_dir() else None


def _attr(obj: StyleLike | Mapping[str, Any] | ClipLike, key: str) -> Any:
    return obj[key] if isinstance(obj, Mapping) else getattr(obj, key)


def hex_to_ass_color(hex_color: str, *, inline: bool = False) -> str:
    """Konversi warna hex `#RRGGBB` ke format BGR ASS (`&H00BBGGRR` atau `&HBBGGRR&`)."""
    raw = hex_color.strip().lstrip("#")
    if len(raw) != 6:
        raise ValueError(f"Format warna hex tidak valid: {hex_color!r}")
    int(raw, 16)
    rr, gg, bb = raw[0:2].upper(), raw[2:4].upper(), raw[4:6].upper()
    if inline:
        return f"&H{bb}{gg}{rr}&"
    return f"&H00{bb}{gg}{rr}"


def format_timestamp(ms: int) -> str:
    """Format milidetik menjadi stempel waktu ASS `H:MM:SS.cc` (centidetik)."""
    cs = max(0, round(ms / 10))
    total_s, cc = divmod(cs, 100)
    total_m, sec = divmod(total_s, 60)
    hour, minute = divmod(total_m, 60)
    return f"{hour}:{minute:02d}:{sec:02d}.{cc:02d}"


def escape_ass_text(text: str) -> str:
    """Escape kurung kurawal agar tidak dianggap tag ASS dan rapikan baris baru."""
    cleaned = text.replace("\r\n", " ").replace("\n", " ").replace("\r", " ")
    return cleaned.replace("{", r"\{").replace("}", r"\}")


def _escape_filter_path(path: Path) -> str:
    return path.as_posix().replace("\\", "/").replace(":", r"\:").replace("'", r"\'")


def ffmpeg_ass_filter(ass_path: Path, fonts_dir: Path | None = None) -> str:
    """Bangun string filter `ass=...` untuk opsi `-vf` / `-filter_complex` FFmpeg."""
    parts = [f"filename='{_escape_filter_path(ass_path)}'"]
    if fonts_dir is not None:
        parts.append(f"fontsdir='{_escape_filter_path(fonts_dir)}'")
    return "ass=" + ":".join(parts)


def _format_word(text: str, uppercase: bool) -> str:
    val = text.upper() if uppercase else text
    return escape_ass_text(val)


def _word_highlight_text(
    words: Sequence[Any],
    active_idx: int,
    primary_inline: str,
    highlight_inline: str,
    uppercase: bool,
    y_pos: int,
) -> str:
    pieces: list[str] = [f"{{\\an5\\pos({PLAY_RES_X // 2},{y_pos})}}"]
    active = words[active_idx]
    k_cs = max(1, round((int(active.end_ms) - int(active.start_ms)) / 10))

    if active_idx > 0:
        before = " ".join(_format_word(w.text, uppercase) for w in words[:active_idx])
        pieces.append(f"{{\\1c{primary_inline}}}{before} ")

    active_txt = _format_word(active.text, uppercase)
    pieces.append(f"{{\\1c{highlight_inline}\\k{k_cs}}}{active_txt}")

    if active_idx + 1 < len(words):
        after = " ".join(_format_word(w.text, uppercase) for w in words[active_idx + 1 :])
        pieces.append(f"{{\\1c{primary_inline}}} {after}")

    return "".join(pieces)


def to_ass(
    lines: Sequence[SubtitleLine],
    style: StyleLike | Mapping[str, Any],
    clip_start_ms: int = 0,
    mode: str | None = None,
) -> str:
    """Konversi baris subtitle Klip ke dokumen ASS lengkap pada kanvas 1080×1920."""
    actual_mode = mode or str(_attr(style, "mode"))
    font_family = str(_attr(style, "font_family"))
    font_size = int(_attr(style, "font_size"))
    primary_hex = str(_attr(style, "primary_color"))
    highlight_hex = str(_attr(style, "highlight_color"))
    outline_hex = str(_attr(style, "outline_color"))
    outline_width = int(_attr(style, "outline_width"))
    uppercase = bool(_attr(style, "uppercase"))
    position_pct = int(_attr(style, "position_pct"))

    y_pos = round(PLAY_RES_Y * position_pct / 100)
    margin_v = max(0, PLAY_RES_Y - y_pos)

    primary_style = hex_to_ass_color(primary_hex)
    secondary_style = hex_to_ass_color(highlight_hex)
    outline_style = hex_to_ass_color(outline_hex)
    primary_inline = hex_to_ass_color(primary_hex, inline=True)
    highlight_inline = hex_to_ass_color(highlight_hex, inline=True)

    header = [
        "[Script Info]",
        "ScriptType: v4.00+",
        f"PlayResX: {PLAY_RES_X}",
        f"PlayResY: {PLAY_RES_Y}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        (
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
            "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, "
            "ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, "
            "MarginL, MarginR, MarginV, Encoding"
        ),
        (
            f"Style: Default,{font_family},{font_size},{primary_style},{secondary_style},"
            f"{outline_style},&H80000000,-1,0,0,0,100,100,0,0,1,{outline_width},0,2,"
            f"60,60,{margin_v},1"
        ),
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    events: list[str] = []
    pos_tag = f"{{\\an5\\pos({PLAY_RES_X // 2},{y_pos})}}"

    for line in lines:
        if int(line.end_ms) <= int(clip_start_ms):
            continue
        if actual_mode == "word_highlight" and line.words:
            prev_end_rel: int | None = None
            for idx, word in enumerate(line.words):
                next_raw = (
                    int(line.words[idx + 1].start_ms)
                    if idx + 1 < len(line.words)
                    else int(line.end_ms)
                )
                if next_raw <= int(clip_start_ms):
                    continue
                start_rel = max(0, int(word.start_ms) - int(clip_start_ms))
                if prev_end_rel is not None and start_rel < prev_end_rel:
                    start_rel = prev_end_rel
                end_rel = max(start_rel + 10, next_raw - int(clip_start_ms))
                prev_end_rel = end_rel
                text = _word_highlight_text(
                    line.words,
                    idx,
                    primary_inline,
                    highlight_inline,
                    uppercase,
                    y_pos,
                )
                events.append(
                    f"Dialogue: 0,{format_timestamp(start_rel)},{format_timestamp(end_rel)},"
                    f"Default,,0,0,0,,{text}"
                )
        else:
            start_rel = max(0, int(line.start_ms) - int(clip_start_ms))
            end_rel = max(start_rel + 10, int(line.end_ms) - int(clip_start_ms))
            rendered_text = _format_word(line.text, uppercase)
            events.append(
                f"Dialogue: 0,{format_timestamp(start_rel)},{format_timestamp(end_rel)},"
                f"Default,,0,0,0,,{pos_tag}{rendered_text}"
            )

    return "\n".join(header + events) + "\n"
