"""Layout Tersimpan (FR-030, K-84): susunan Klip bernama yang disalin ke Klip lain.

Isi disalin saat disimpan dan disalin lagi saat diterapkan; Klip tidak merujuk ke layout.
"""

from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from klipin import assets, clips, layouts
from klipin import texts as clip_texts
from klipin.api.errors import ApiError
from klipin.db.models import Clip, LayoutPreset, SavedLayout, SavedLayoutLayer, SourceStream, utcnow
from klipin.layout import frame_crop

MAX_LAYOUTS = 50
PLACEMENT_KEYS = ("position_x_pct", "position_y_pct", "enabled")
MIN_ITEM_MS = 100  # durasi minimum lapisan & teks (CHECK clip_layers/clip_texts)
MSG_NAME_TAKEN = "Nama layout sudah dipakai."
MSG_LIMIT = f"Maksimal {MAX_LAYOUTS} layout tersimpan."
MSG_ASPECT_SKIPPED = ("Rasio & area tampil tidak diterapkan ke {n} klip karena video sumbernya "
                      "sudah dihapus.")


def _get(session: Session, layout_id: int) -> SavedLayout:
    layout = session.get(SavedLayout, layout_id)
    if layout is None:
        raise ApiError(404, "NOT_FOUND", "Layout tersimpan tidak ditemukan.")
    return layout


def _layers(session: Session, layout_id: int) -> list[SavedLayoutLayer]:
    return list(session.scalars(select(SavedLayoutLayer)
                                .where(SavedLayoutLayer.saved_layout_id == layout_id)
                                .order_by(SavedLayoutLayer.sort_order, SavedLayoutLayer.id)))


def serialize(session: Session, layout: SavedLayout) -> dict[str, Any]:
    preset = session.get(LayoutPreset, layout.layout_preset_id)
    layer_count = session.scalar(select(func.count()).where(
        SavedLayoutLayer.saved_layout_id == layout.id))
    return {"id": layout.id, "name": layout.name,
            "layout_preset": {"id": preset.id, "code": preset.code, "name": preset.name},
            "subtitle_style_id": layout.subtitle_style_id,
            "region_count": len(layout.regions), "layer_count": layer_count,
            "text_count": len(layout.texts),
            "aspect_ratio": layout.aspect_ratio, "frame_crop": layout.frame_crop,
            "created_at": layout.created_at, "updated_at": layout.updated_at}


def list_layouts(session: Session) -> list[dict[str, Any]]:
    rows = session.scalars(select(SavedLayout).order_by(func.lower(SavedLayout.name)))
    return [serialize(session, r) for r in rows]


def _check_name(session: Session, name: str, own_id: int | None = None) -> None:
    # lower() SQLite, sama dengan index unik (Python lower() juga melipat huruf non-ASCII)
    taken = session.scalar(select(SavedLayout.id).where(
        func.lower(SavedLayout.name) == func.lower(name), SavedLayout.id != (own_id or 0)))
    if taken is not None:
        raise ApiError(409, "INVALID_STATE", MSG_NAME_TAKEN,
                       {"existing_saved_layout_id": str(taken)})


def _clip(session: Session, clip_id: int) -> Clip:
    clip = session.get(Clip, clip_id)
    if clip is None:
        raise ApiError(404, "NOT_FOUND", "Klip tidak ditemukan.")
    return clip


def _fill(session: Session, layout: SavedLayout, clip: Clip) -> None:
    """Salin susunan Klip ke `layout` (lapisan lama diganti)."""
    conn = session.connection()
    code = session.get(LayoutPreset, clip.layout_preset_id).code
    allowed = layouts.ROLES_BY_PRESET[code]
    _, regions = layouts.effective_regions(conn, clip.id)  # sama seperti render
    overrides = clip.subtitle_overrides or {}
    layout.layout_preset_id = clip.layout_preset_id
    layout.regions = [{k: r[k] for k in ("role", "x", "y", "w", "h")}
                      for r in regions if r["role"] in allowed]
    layout.subtitle_style_id = clip.subtitle_style_id
    layout.subtitle_placement = {k: overrides[k] for k in PLACEMENT_KEYS
                                 if overrides.get(k) is not None}
    layout.source_volume_pct = clip.source_volume_pct
    layout.aspect_ratio = clip.aspect_ratio
    layout.frame_crop = clip.frame_crop
    layout.texts = [{k: t[k] for k in clip_texts.FIELDS}
                    for t in clip_texts.clip_texts(conn, clip.id)]
    layout.updated_at = utcnow()
    session.flush()
    session.query(SavedLayoutLayer).filter(SavedLayoutLayer.saved_layout_id == layout.id).delete()
    for order, row in enumerate(assets.clip_layers(conn, clip.id)):
        session.add(SavedLayoutLayer(saved_layout_id=layout.id, sort_order=order,
                                     **{k: row[k] for k in assets.LAYER_FIELDS}))
        session.flush()  # satu per satu: pk() nullable tidak bisa jadi sentinel insert massal


def create(session: Session, name: str, clip_id: int) -> dict[str, Any]:
    _check_name(session, name)
    if session.scalar(select(func.count()).select_from(SavedLayout)) >= MAX_LAYOUTS:
        raise ApiError(409, "INVALID_STATE", MSG_LIMIT)
    clip = _clip(session, clip_id)
    layout = SavedLayout(name=name, layout_preset_id=clip.layout_preset_id)
    session.add(layout)
    _fill(session, layout, clip)
    session.commit()
    return serialize(session, layout)


def update(session: Session, layout_id: int, name: str | None,
           clip_id: int | None) -> dict[str, Any]:
    layout = _get(session, layout_id)
    if name is not None:
        _check_name(session, name, layout.id)
        layout.name = name
        layout.updated_at = utcnow()
    if clip_id is not None:
        _fill(session, layout, _clip(session, clip_id))
    session.commit()
    return serialize(session, layout)


def delete(session: Session, layout_id: int) -> None:
    session.delete(_get(session, layout_id))
    session.commit()


def _fit(items: list[dict[str, Any]], clip_ms: int) -> tuple[list[dict[str, Any]], int]:
    """Pangkas waktu ke durasi hasil Klip; (yang terpasang, jumlah yang dibuang)."""
    kept = []
    for item in items:
        if item.get("role") in ("intro", "outro"):
            kept.append(item)
            continue
        if item["start_ms"] >= clip_ms:
            continue
        duration = item["duration_ms"]
        if duration is not None:
            duration = min(duration, clip_ms - item["start_ms"])
            if duration < MIN_ITEM_MS:
                continue
        kept.append({**item, "duration_ms": duration})
    return kept, len(items) - len(kept)


def _apply_one(session: Session, clip: Clip, layout: SavedLayout,
               layers: list[dict[str, Any]]) -> tuple[int, int, bool]:
    """Pasang layout ke satu Klip; (lapisan dibuang, teks dibuang, rasio dilewati)."""
    clip_ms = clips.effective_ms(clip)
    aspect_skipped = _apply_frame(session, clip, layout)
    clip.layout_preset_id = layout.layout_preset_id
    # layout tanpa region → override dihapus, Klip kembali ke default Kanal/deteksi
    layouts._upsert(session, {"clip_id": clip.id}, layout.regions, set())
    fitted_layers, dropped_layers = _fit(layers, clip_ms)
    assets.replace_layers(session, clip, fitted_layers, layout.source_volume_pct)
    fitted_texts, dropped_texts = _fit(layout.texts, clip_ms)
    clip_texts.replace_texts(session, clip, fitted_texts)
    if layout.subtitle_style_id is not None:
        clip.subtitle_style_id = layout.subtitle_style_id
    overrides = {k: v for k, v in (clip.subtitle_overrides or {}).items()
                 if k not in PLACEMENT_KEYS}
    # bentuk lengkap §6.3: editor subtitle membaca `words` & pemisah baris
    clip.subtitle_overrides = {"words": {}, "line_breaks_after_word_ids": [], **overrides,
                               **layout.subtitle_placement}
    if clip.status in ("rendered", "render_failed"):  # 03-user-flow §4.3: edit → approved
        clip.status = "approved"
    clip.updated_at = utcnow()
    return dropped_layers, dropped_texts, aspect_skipped


def _apply_frame(session: Session, clip: Clip, layout: SavedLayout) -> bool:
    """Salin rasio & area tampil; True bila dilewati karena video sumber sudah dihapus."""
    stream = session.get(SourceStream, clip.source_stream_id)
    crop = layout.frame_crop
    if stream.source_deleted_at:
        return (layout.aspect_ratio, crop) != (clip.aspect_ratio, clip.frame_crop)
    if crop is not None and stream.video_width and stream.video_height:
        # sumber lain bisa beda ukuran: pasang ulang agar tetap 16:9 di frame Klip ini
        crop = frame_crop.fit(crop, stream.video_width, stream.video_height)
    clip.aspect_ratio = layout.aspect_ratio
    clip.frame_crop = crop
    return False


def apply(session: Session, clip_id: int, layout_id: int, to_stream: bool) -> dict[str, Any]:
    """Terapkan layout ke Klip (dan Klip `candidate`/`approved` lain di stream-nya), atomik."""
    clip = _clip(session, clip_id)
    if clip.status == "rendering":
        raise ApiError(409, "INVALID_STATE", clips.MSG_LOCKED)
    layout = _get(session, layout_id)
    layers = [{**{k: getattr(r, k) for k in assets.LAYER_FIELDS}, "loop": bool(r.loop)}
              for r in _layers(session, layout.id)]
    others: list[Clip] = []
    if to_stream:
        others = list(session.scalars(select(Clip).where(
            Clip.source_stream_id == clip.source_stream_id, Clip.id != clip.id,
            Clip.status.in_(layouts.FOLLOWERS)).order_by(Clip.id)))
    dropped_layers = dropped_texts = aspect_skipped = 0
    for target in (clip, *others):
        a, b, skipped = _apply_one(session, target, layout, layers)
        dropped_layers, dropped_texts = dropped_layers + a, dropped_texts + b
        aspect_skipped += skipped
    session.commit()
    warnings = [f"{n} {label} di luar durasi klip tidak dipasang."
                for n, label in ((dropped_layers, "lapisan"), (dropped_texts, "teks")) if n]
    if aspect_skipped:
        warnings.append(MSG_ASPECT_SKIPPED.format(n=aspect_skipped))
    return {"clip": clips.detail(session, clip), "affected_clip_ids": [c.id for c in others],
            "warnings": warnings}
