"""Generator file Advanced SubStation Alpha (.ass) memakai pysubs2 untuk render FFmpeg libass (FR-017, ADR-005)."""

from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pysubs2

from klipin.config import ROOT_DIR
from klipin.subtitles.build import ClipLike, StyleLike, SubtitleLine

PLAY_RES_X = 1080
PLAY_RES_Y = 1920
# Lebar bungkus baris = PLAY_RES_X - 2 x MARGIN_X (berlaku juga dengan \pos). Pratinjau di
# frontend (`src/editor/subtitleLook.ts`) memakai lebar yang sama; ubah keduanya bersamaan.
MARGIN_X = 86
FONTS_DIR = ROOT_DIR / "fonts"


def default_fonts_dir() -> Path | None:
    """Kembalikan folder `fonts/` bawaan jika tersedia."""
    return FONTS_DIR if FONTS_DIR.is_dir() else None


def _attr(obj: StyleLike | Mapping[str, Any] | ClipLike, key: str) -> Any:
    return obj[key] if isinstance(obj, Mapping) else getattr(obj, key)


def _rgb_from_hex(hex_color: str) -> tuple[int, int, int]:
    raw = hex_color.strip().lstrip("#")
    if len(raw) != 6:
        raise ValueError(f"Format warna hex tidak valid: {hex_color!r}")
    return int(raw[0:2], 16), int(raw[2:4], 16), int(raw[4:6], 16)


def _pysubs2_color(hex_color: str, alpha: int = 0) -> pysubs2.Color:
    r, g, b = _rgb_from_hex(hex_color)
    return pysubs2.Color(r, g, b, alpha)


def hex_to_ass_color(hex_color: str, *, inline: bool = False) -> str:
    """Konversi warna hex `#RRGGBB` ke format BGR ASS (`&H00BBGGRR` atau `&HBBGGRR&`)."""
    r, g, b = _rgb_from_hex(hex_color)
    if inline:
        return f"&H{b:02X}{g:02X}{r:02X}&"
    return f"&H00{b:02X}{g:02X}{r:02X}"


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
    x_pos: int = PLAY_RES_X // 2,
) -> str:
    pieces: list[str] = [f"{{\\an5\\pos({x_pos},{y_pos})}}"]
    active = words[active_idx]

    if active_idx > 0:
        before = " ".join(_format_word(w.text, uppercase) for w in words[:active_idx])
        pieces.append(f"{{\\1c{primary_inline}}}{before} ")

    active_txt = _format_word(active.text, uppercase)
    # Tanpa tag \k: tiap kata sudah punya event sendiri, dan \k membuat libass menggabungkan
    # kata sesudahnya ke suku karaoke yang sama sehingga ikut berwarna highlight.
    pieces.append(f"{{\\1c{highlight_inline}}}{active_txt}")

    if active_idx + 1 < len(words):
        after = " ".join(_format_word(w.text, uppercase) for w in words[active_idx + 1 :])
        pieces.append(f"{{\\1c{primary_inline}}} {after}")

    return "".join(pieces)


def to_ass(
    lines: Sequence[SubtitleLine],
    style: StyleLike | Mapping[str, Any],
    clip_start_ms: int = 0,
    mode: str | None = None,
    position_x_pct: int | None = None,
    position_y_pct: int | None = None,
    canvas: tuple[int, int] = (PLAY_RES_X, PLAY_RES_Y),
) -> str:
    """Konversi baris subtitle Klip ke dokumen ASS memakai pysubs2 pada kanvas render.

    Ukuran font dan outline tidak diskalakan di kanvas 16:9: versi yang diskalakan terlalu kecil
    dibaca di HP (FR-031). Kanvas hanya mengubah PlayRes dan posisi."""
    res_x, res_y = canvas
    actual_mode = mode or str(_attr(style, "mode"))
    font_family = str(_attr(style, "font_family"))
    font_size = int(_attr(style, "font_size"))
    primary_hex = str(_attr(style, "primary_color"))
    highlight_hex = str(_attr(style, "highlight_color"))
    outline_hex = str(_attr(style, "outline_color"))
    outline_width = int(_attr(style, "outline_width"))
    uppercase = bool(_attr(style, "uppercase"))
    eff_x_pct = 50 if position_x_pct is None else int(position_x_pct)
    eff_y_pct = int(_attr(style, "position_pct")) if position_y_pct is None else int(position_y_pct)

    x_pos = round(res_x * eff_x_pct / 100)
    y_pos = round(res_y * eff_y_pct / 100)
    margin_v = max(0, res_y - y_pos)

    primary_inline = hex_to_ass_color(primary_hex, inline=True)
    highlight_inline = hex_to_ass_color(highlight_hex, inline=True)

    subs = pysubs2.SSAFile()
    # 0 = bungkus otomatis dengan baris seimbang, agar baris panjang tidak terpotong di tepi video
    subs.info["WrapStyle"] = "0"
    subs.info["ScaledBorderAndShadow"] = "yes"
    subs.info["PlayResX"] = str(res_x)
    subs.info["PlayResY"] = str(res_y)

    subs.styles["Default"] = pysubs2.SSAStyle(
        fontname=font_family,
        fontsize=font_size,
        primarycolor=_pysubs2_color(primary_hex),
        secondarycolor=_pysubs2_color(highlight_hex),
        outlinecolor=_pysubs2_color(outline_hex),
        backcolor=pysubs2.Color(0, 0, 0, 128),
        bold=True,
        borderstyle=1,
        outline=float(outline_width),
        shadow=0.0,
        alignment=pysubs2.Alignment.BOTTOM_CENTER,
        marginl=MARGIN_X,
        marginr=MARGIN_X,
        marginv=margin_v,
        encoding=1,
    )

    pos_tag = f"{{\\an5\\pos({x_pos},{y_pos})}}"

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
                    x_pos=x_pos,
                )
                subs.events.append(
                    pysubs2.SSAEvent(start=start_rel, end=end_rel, style="Default", text=text)
                )
        else:
            start_rel = max(0, int(line.start_ms) - int(clip_start_ms))
            end_rel = max(start_rel + 10, int(line.end_ms) - int(clip_start_ms))
            rendered_text = _format_word(line.text, uppercase)
            subs.events.append(
                pysubs2.SSAEvent(
                    start=start_rel,
                    end=end_rel,
                    style="Default",
                    text=f"{pos_tag}{rendered_text}",
                )
            )

    rendered = subs.to_string("ass")
    return rendered if rendered.endswith("\n") else rendered + "\n"
