"""Teks bebas per Klip (FR-029): simpan, kirim ke UI, dan ubah jadi event ASS untuk render.

Waktu teks = waktu hasil (setelah potongan dirapatkan, sebelum intro), sama seperti lapisan.
Teks dirender oleh libass di file ASS yang sama dengan subtitle, di atas subtitle (Layer 1).
"""

from collections.abc import Sequence
from typing import Any

import pysubs2
from sqlalchemy import Connection, text
from sqlalchemy.orm import Session

from klipin.db.models import Clip, ClipText
from klipin.subtitles.ass import PLAY_RES_X, PLAY_RES_Y, hex_to_ass_color

MAX_TEXTS = 20
FIELDS = ("text", "start_ms", "duration_ms", "x_pct", "y_pct", "font_size", "color",
          "outline_color", "outline_width")
FONT = "Montserrat"


def clip_texts(conn: Connection, clip_id: int) -> list[dict[str, Any]]:
    rows = conn.execute(text(
        "SELECT id, " + ", ".join(FIELDS) + " FROM clip_texts WHERE clip_id = :c "
        "ORDER BY sort_order, id"), {"c": clip_id}).mappings()
    return [dict(r) for r in rows]


def replace_texts(session: Session, clip: Clip, items: list[dict[str, Any]]) -> None:
    """Ganti seluruh teks Klip (urutan daftar = urutan tumpukan). Tidak melakukan commit."""
    session.query(ClipText).filter(ClipText.clip_id == clip.id).delete()
    session.flush()
    for order, item in enumerate(items[:MAX_TEXTS]):
        session.add(ClipText(clip_id=clip.id, sort_order=order, **{k: item[k] for k in FIELDS}))
        session.flush()  # satu per satu: pk() nullable tidak bisa jadi sentinel insert massal


def _escape(value: str) -> str:
    lines = value.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    # libass tidak punya escape untuk "\" (mis. "\N" jadi baris baru), jadi diganti tanda mirip
    safe = [ln.replace("\\", "⧵").replace("{", r"\{").replace("}", r"\}") for ln in lines]
    return r"\N".join(safe)


def ass_events(items: Sequence[dict[str, Any]], offset_ms: int = 0,
               canvas: tuple[int, int] = (PLAY_RES_X, PLAY_RES_Y)) -> list[pysubs2.SSAEvent]:
    """Event ASS tiap teks. `offset_ms` = awal jendela render di waktu hasil (pratinjau 5 dtk)."""
    out = []
    for item in items:
        start = int(item["start_ms"]) - offset_ms
        end = start + int(item["duration_ms"])
        if end <= 0 or not str(item["text"]).strip():
            continue
        x = round(canvas[0] * float(item["x_pct"]) / 100)
        y = round(canvas[1] * float(item["y_pct"]) / 100)
        tags = (f"\\an5\\pos({x},{y})\\fn{FONT}\\fs{int(item['font_size'])}\\b1"
                f"\\1c{hex_to_ass_color(str(item['color']), inline=True)}"
                f"\\3c{hex_to_ass_color(str(item['outline_color']), inline=True)}"
                f"\\bord{int(item['outline_width'])}\\shad0")
        out.append(pysubs2.SSAEvent(start=max(0, start), end=end, layer=1, style="Default",
                                    text="{" + tags + "}" + _escape(str(item["text"]))))
    return out


def add_to_ass(ass_text: str, items: Sequence[dict[str, Any]], offset_ms: int = 0,
               canvas: tuple[int, int] = (PLAY_RES_X, PLAY_RES_Y)) -> str:
    """Tambahkan teks ke dokumen ASS hasil `subtitles.to_ass` (subtitle boleh kosong)."""
    if not items:
        return ass_text
    subs = pysubs2.SSAFile.from_string(ass_text)
    subs.events.extend(ass_events(items, offset_ms, canvas))
    rendered = subs.to_string("ass")
    return rendered if rendered.endswith("\n") else rendered + "\n"
