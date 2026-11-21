"""CRUD Gaya Subtitle (`subtitle_styles`) beserta proteksi gaya bawaan & referensi (FR-017)."""

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from klipin import app_settings
from klipin.api.errors import ApiError
from klipin.db.models import Clip, Setting, SubtitleStyle, utcnow

DEFAULT_VALUES: dict[str, Any] = {
    "mode": "word_highlight",
    "font_family": "Montserrat",
    "font_size": 64,
    "primary_color": "#FFFFFF",
    "highlight_color": "#FFD400",
    "outline_color": "#000000",
    "outline_width": 4,
    "uppercase": 0,
    "max_words_per_line": 3,
    "max_chars_per_line": 42,
    "position_pct": 70,
}


def style_dict(s: SubtitleStyle) -> dict[str, Any]:
    return {
        "id": s.id,
        "name": s.name,
        "is_builtin": bool(s.is_builtin),
        "mode": s.mode,
        "font_family": s.font_family,
        "font_size": s.font_size,
        "primary_color": s.primary_color,
        "highlight_color": s.highlight_color,
        "outline_color": s.outline_color,
        "outline_width": s.outline_width,
        "uppercase": bool(s.uppercase),
        "max_words_per_line": s.max_words_per_line,
        "max_chars_per_line": s.max_chars_per_line,
        "position_pct": s.position_pct,
    }


def list_styles(session: Session) -> list[dict[str, Any]]:
    rows = session.scalars(select(SubtitleStyle).order_by(SubtitleStyle.is_builtin.desc(), SubtitleStyle.id))
    return [style_dict(s) for s in rows]


def get_style(session: Session, style_id: int) -> SubtitleStyle:
    style = session.get(SubtitleStyle, style_id)
    if style is None:
        raise ApiError(404, "NOT_FOUND", "Gaya Subtitle tidak ditemukan.")
    return style


def _ensure_unique_name(session: Session, name: str, exclude_id: int | None = None) -> None:
    query = select(SubtitleStyle.id).where(func.lower(SubtitleStyle.name) == name.lower())
    if exclude_id is not None:
        query = query.where(SubtitleStyle.id != exclude_id)
    existing = session.scalar(query)
    if existing is not None:
        raise ApiError(
            409,
            "INVALID_STATE",
            "Gaya Subtitle dengan nama ini sudah ada.",
            {"name": "Nama gaya sudah dipakai."},
        )


def create_style(session: Session, data: dict[str, Any]) -> dict[str, Any]:
    name = str(data["name"])
    _ensure_unique_name(session, name)

    source_id = data.get("source_style_id")
    if source_id is not None:
        src = get_style(session, int(source_id))
        base = {k: getattr(src, k) for k in DEFAULT_VALUES}
    else:
        base = dict(DEFAULT_VALUES)

    for key in DEFAULT_VALUES:
        if key in data:
            val = data[key]
            base[key] = int(bool(val)) if key == "uppercase" else val

    style = SubtitleStyle(name=name, is_builtin=0, **base)
    session.add(style)
    session.commit()
    return style_dict(style)


def patch_style(session: Session, style_id: int, changes: dict[str, Any]) -> dict[str, Any]:
    style = get_style(session, style_id)
    if style.is_builtin:
        raise ApiError(
            409,
            "INVALID_STATE",
            "Gaya Subtitle bawaan tidak bisa diubah. Gandakan terlebih dahulu.",
        )

    old_name = style.name
    if "name" in changes:
        _ensure_unique_name(session, str(changes["name"]), exclude_id=style_id)

    for key, val in changes.items():
        if key == "uppercase":
            setattr(style, key, int(bool(val)))
        else:
            setattr(style, key, val)

    if "name" in changes and changes["name"] != old_name:
        default_row = session.get(Setting, "default_subtitle_style")
        if default_row is not None and default_row.value == old_name:
            default_row.value = changes["name"]
            default_row.updated_at = utcnow()

    style.updated_at = utcnow()
    session.commit()
    return style_dict(style)


def delete_style(session: Session, style_id: int) -> dict[str, Any]:
    style = get_style(session, style_id)
    if style.is_builtin:
        raise ApiError(409, "INVALID_STATE", "Gaya Subtitle bawaan tidak bisa dihapus.")

    used_by_clip = (
        session.scalar(select(Clip.id).where(Clip.subtitle_style_id == style_id).limit(1)) is not None
    )
    is_default = app_settings.value(session.connection(), "default_subtitle_style") == style.name
    if used_by_clip or is_default:
        raise ApiError(409, "INVALID_STATE", "Gaya Subtitle sedang dipakai dan tidak bisa dihapus.")

    session.delete(style)
    session.commit()
    return {"deleted": True}
