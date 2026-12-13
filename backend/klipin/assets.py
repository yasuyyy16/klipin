"""Pustaka file media Pengguna dan lapisan edit per Klip (FR-028).

File disimpan di `{KLIPIN_HOME}/assets/{id}.{ext}`: path selalu dibangun dari baris database,
tidak pernah dari nama file kiriman Pengguna.
"""

import shutil
from pathlib import Path, PurePosixPath
from typing import Any

from sqlalchemy import Connection, func, select, text
from sqlalchemy.orm import Session

from klipin.api.errors import ApiError
from klipin.config import get_config
from klipin.db.models import Clip, ClipLayer, MediaAsset, SavedLayoutLayer, utcnow
from klipin.media import composite, probe

MB = 1024 * 1024
MAX_BYTES = {"image": 20 * MB, "audio": 100 * MB, "video": 500 * MB}
MAX_LAYERS = 20
# ekstensi -> (jenis, nama demuxer ffprobe yang diterima). Isi file harus cocok, sehingga
# playlist (HLS/concat) yang menyamar sebagai media ditolak.
_ISO = {"mov", "mp4", "m4a"}
_MATROSKA = {"matroska", "webm"}
TYPES: dict[str, tuple[str, set[str]]] = {
    "png": ("image", {"png_pipe", "image2"}),
    "jpg": ("image", {"jpeg_pipe", "image2"}),
    "jpeg": ("image", {"jpeg_pipe", "image2"}),
    "webp": ("image", {"webp_pipe", "image2"}),
    "mp3": ("audio", {"mp3"}),
    "m4a": ("audio", _ISO),
    "aac": ("audio", {"aac"}),
    "wav": ("audio", {"wav"}),
    "ogg": ("audio", {"ogg"}),
    "flac": ("audio", {"flac"}),
    "mp4": ("video", _ISO),
    "mov": ("video", _ISO),
    "webm": ("video", _MATROSKA),
    "mkv": ("video", _MATROSKA),
}
CONTENT_TYPES = {
    "png": "image/png", "jpg": "image/jpeg", "jpeg": "image/jpeg", "webp": "image/webp",
    "mp3": "audio/mpeg", "m4a": "audio/mp4", "aac": "audio/aac", "wav": "audio/wav",
    "ogg": "audio/ogg", "flac": "audio/flac", "mp4": "video/mp4", "mov": "video/quicktime",
    "webm": "video/webm", "mkv": "video/x-matroska",
}
MSG_TYPE = ("Jenis file tidak didukung. Pakai gambar (PNG, JPG, WebP), audio (MP3, M4A, AAC, "
            "WAV, OGG, FLAC), atau video (MP4, MOV, WebM, MKV).")
MSG_UNREADABLE = "File tidak bisa dibaca sebagai media. Coba file lain."


def invalid(message: str, field: str = "file") -> ApiError:
    return ApiError(400, "VALIDATION_ERROR", message, {field: message})


def assets_dir() -> Path:
    return get_config().klipin_home / "assets"


def file_path(asset_id: int, ext: str) -> Path:
    return assets_dir() / f"{int(asset_id)}.{ext}"


def cache_dir(asset_id: int) -> Path:
    """Cache waveform per file; ikut dihapus bersama filenya."""
    return assets_dir() / "cache" / str(int(asset_id))


def classify(name: str) -> tuple[str, str, str]:
    """(nama tampil, ekstensi, jenis) dari nama file kiriman; hanya untuk label & ekstensi."""
    clean = PurePosixPath(name.replace("\\", "/")).name.strip()[:200]
    ext = clean.rsplit(".", 1)[-1].lower() if "." in clean else ""
    if ext not in TYPES:
        raise invalid(MSG_TYPE)
    return clean, ext, TYPES[ext][0]


def size_error(kind: str) -> ApiError:
    label = {"image": "Gambar", "audio": "Audio", "video": "Video"}[kind]
    return invalid(f"{label} maksimal {MAX_BYTES[kind] // MB} MB.")


def inspect_file(path: Path, ext: str) -> dict[str, Any]:
    """Cek isi file lewat FFprobe: format harus sesuai ekstensi dan punya trek yang tepat."""
    kind, formats = TYPES[ext]
    try:
        names = set(probe.format_names(path))
        info = probe.probe_video(path)
    except ValueError:
        raise invalid(MSG_UNREADABLE) from None
    if not names & formats:
        raise invalid(MSG_UNREADABLE)
    if kind == "audio":
        if not info.has_audio or not info.duration_ms:
            raise invalid(MSG_UNREADABLE)
        return {"duration_ms": info.duration_ms, "width": None, "height": None, "has_audio": 1}
    if not info.has_video or not info.width or not info.height:
        raise invalid(MSG_UNREADABLE)
    if kind == "image":
        return {"duration_ms": None, "width": info.width, "height": info.height, "has_audio": 0}
    if not info.duration_ms:
        raise invalid(MSG_UNREADABLE)
    return {"duration_ms": info.duration_ms, "width": info.width, "height": info.height,
            "has_audio": int(info.has_audio)}


def serialize(asset: MediaAsset, used_count: int = 0, saved_layout_count: int = 0,
              script_count: int = 0) -> dict[str, Any]:
    return {
        "id": asset.id, "kind": asset.kind, "name": asset.name, "size_bytes": asset.size_bytes,
        "duration_ms": asset.duration_ms, "width": asset.width, "height": asset.height,
        "has_audio": bool(asset.has_audio), "created_at": asset.created_at,
        "used_count": used_count, "saved_layout_count": saved_layout_count,
        "script_count": script_count,
        "url": f"/api/v1/media/assets/{asset.id}",
    }


def register(session: Session, temp: Path, name: str, ext: str) -> dict[str, Any]:
    """Validasi file sementara lalu pindahkan ke pustaka. Pemanggil menghapus `temp` bila gagal."""
    meta = inspect_file(temp, ext)
    asset = MediaAsset(kind=TYPES[ext][0], name=name, ext=ext, size_bytes=temp.stat().st_size,
                       **meta)
    session.add(asset)
    session.flush()
    temp.replace(file_path(asset.id, ext))
    session.commit()
    session.refresh(asset)
    return serialize(asset)


def script_counts(session: Session) -> dict[int, int]:
    """Jumlah Naskah yang memakai tiap file sebagai gambar adegan (K-99)."""
    return dict(session.execute(text(
        "SELECT json_extract(j.value, '$.asset_id') AS asset_id, count(DISTINCT s.id) "
        "FROM scripts s, json_each(s.scenes) j WHERE asset_id IS NOT NULL GROUP BY asset_id"
    )).all())


def list_assets(session: Session) -> list[dict[str, Any]]:
    used = dict(session.execute(
        select(ClipLayer.asset_id, func.count(func.distinct(ClipLayer.clip_id)))
        .group_by(ClipLayer.asset_id)).all())
    saved = dict(session.execute(
        select(SavedLayoutLayer.asset_id, func.count(func.distinct(SavedLayoutLayer.saved_layout_id)))
        .group_by(SavedLayoutLayer.asset_id)).all())
    rows = session.scalars(select(MediaAsset).order_by(MediaAsset.id.desc()))
    in_scripts = script_counts(session)
    return [serialize(a, used.get(a.id, 0), saved.get(a.id, 0), in_scripts.get(a.id, 0))
            for a in rows]


def get_asset(session: Session, asset_id: int) -> MediaAsset:
    asset = session.get(MediaAsset, asset_id)
    if asset is None:
        raise ApiError(404, "NOT_FOUND", "File tidak ditemukan.")
    return asset


def delete_asset(session: Session, asset_id: int) -> None:
    asset = get_asset(session, asset_id)
    used = session.scalar(select(func.count(func.distinct(ClipLayer.clip_id)))
                          .where(ClipLayer.asset_id == asset.id))
    saved = session.scalar(select(func.count(func.distinct(SavedLayoutLayer.saved_layout_id)))
                           .where(SavedLayoutLayer.asset_id == asset.id))
    in_scripts = script_counts(session).get(asset.id, 0)
    if used or saved or in_scripts:
        where = [f"{n} {label}" for n, label in ((used, "klip"), (saved, "layout tersimpan"),
                                                 (in_scripts, "naskah")) if n]
        todo = [step for n, step in ((used, "lepas dari klip itu"),
                                     (saved, "hapus atau timpa layout itu"),
                                     (in_scripts, "ganti gambar di naskah itu")) if n]
        action = " serta ".join(todo)
        raise ApiError(409, "INVALID_STATE", f"File masih dipakai di {' dan '.join(where)}. "
                       f"{action[0].upper()}{action[1:]} dulu.")
    path = file_path(asset.id, asset.ext)
    cache = cache_dir(asset.id)
    session.delete(asset)
    session.commit()
    path.unlink(missing_ok=True)
    shutil.rmtree(cache, ignore_errors=True)


LAYER_FIELDS = ("asset_id", "role", "start_ms", "duration_ms", "trim_start_ms", "fit", "x_pct",
                "y_pct", "width_pct", "volume_pct", "loop")


def clip_layers(conn: Connection, clip_id: int) -> list[dict[str, Any]]:
    """Lapisan Klip urut `sort_order`, digabung data file-nya."""
    rows = conn.execute(text(
        "SELECT l.id, l.asset_id, l.role, l.start_ms, l.duration_ms, l.trim_start_ms, l.fit, "
        "l.x_pct, l.y_pct, l.width_pct, l.volume_pct, l.loop, a.kind, a.name, a.ext, "
        "a.size_bytes, a.duration_ms AS asset_duration_ms, a.has_audio, a.width, a.height "
        "FROM clip_layers l JOIN media_assets a ON a.id = l.asset_id "
        "WHERE l.clip_id = :c ORDER BY l.sort_order, l.id"), {"c": clip_id}).mappings()
    return [dict(r) for r in rows]


def layers_payload(conn: Connection, clip_id: int) -> list[dict[str, Any]]:
    """Bentuk respons API untuk `layers` pada rincian Klip."""
    return [{
        "id": r["id"], **{k: r[k] for k in LAYER_FIELDS}, "loop": bool(r["loop"]),
        "asset": {
            "id": r["asset_id"], "kind": r["kind"], "name": r["name"],
            "duration_ms": r["asset_duration_ms"], "has_audio": bool(r["has_audio"]),
            "width": r["width"], "height": r["height"],
            "url": f"/api/v1/media/assets/{r['asset_id']}",
        },
    } for r in clip_layers(conn, clip_id)]


def render_layers(conn: Connection, clip_id: int) -> list[composite.Layer]:
    out = []
    for r in clip_layers(conn, clip_id):
        path = file_path(r["asset_id"], r["ext"])
        if not path.is_file():
            raise RuntimeError(f"File \"{r['name']}\" yang dipakai klip ini tidak ditemukan.")
        out.append(composite.Layer(
            path=path, kind=r["kind"], role=r["role"], asset_duration_ms=r["asset_duration_ms"],
            has_audio=bool(r["has_audio"]), start_ms=r["start_ms"], duration_ms=r["duration_ms"],
            trim_start_ms=r["trim_start_ms"], fit=r["fit"], x_pct=r["x_pct"], y_pct=r["y_pct"],
            width_pct=r["width_pct"], volume_pct=r["volume_pct"], loop=bool(r["loop"])))
    return out


def _check_layer(asset: MediaAsset, item: dict[str, Any], index: int) -> None:
    field = f"layers.{index}"
    role = item["role"]
    if role == "audio":
        if asset.kind == "image" or not asset.has_audio:
            raise invalid(f"\"{asset.name}\" tidak punya suara.", field)
    elif asset.kind == "audio":
        raise invalid(f"\"{asset.name}\" adalah audio; pakai sebagai musik atau efek suara.",
                       field)
    if asset.duration_ms is not None and item["trim_start_ms"] >= asset.duration_ms:
        raise invalid(f"Titik mulai melewati durasi \"{asset.name}\".", field)


def replace_layers(session: Session, clip: Clip, layers: list[dict[str, Any]],
                   source_volume_pct: int) -> None:
    """Ganti seluruh lapisan Klip (urutan daftar = urutan tumpukan). Tidak melakukan commit."""
    if len(layers) > MAX_LAYERS:
        raise invalid(f"Maksimal {MAX_LAYERS} file per klip.", "layers")
    for role, label in (("intro", "Intro"), ("outro", "Outro")):
        if sum(item["role"] == role for item in layers) > 1:
            raise invalid(f"{label} hanya boleh satu per klip.", "layers")
    for index, item in enumerate(layers):
        asset = session.get(MediaAsset, item["asset_id"])
        if asset is None:
            raise invalid("File tidak ditemukan.", f"layers.{index}")
        _check_layer(asset, item, index)
    session.query(ClipLayer).filter(ClipLayer.clip_id == clip.id).delete()
    session.flush()
    for order, item in enumerate(layers):
        session.add(ClipLayer(clip_id=clip.id, sort_order=order,
                              **{k: item[k] for k in LAYER_FIELDS if k != "loop"},
                              loop=int(item["loop"])))
        session.flush()  # satu per satu: pk() nullable tidak bisa jadi sentinel insert massal
    clip.source_volume_pct = source_volume_pct
    clip.updated_at = utcnow()
    session.flush()


def edit_inputs(conn: Connection, clip_id: int, source_volume_pct: int) -> dict[str, Any] | None:
    """Bagian Manifest Render untuk editan; None bila Klip tanpa editan (hash lama tetap)."""
    from klipin import texts  # impor di sini: texts -> subtitles, hindari impor melingkar

    rows = clip_layers(conn, clip_id)
    text_rows = [{k: r[k] for k in texts.FIELDS} for r in texts.clip_texts(conn, clip_id)]
    if not rows and source_volume_pct == 100 and not text_rows:
        return None
    return {
        "source_volume_pct": source_volume_pct,
        "layers": [{**{k: r[k] for k in LAYER_FIELDS}, "size_bytes": r["size_bytes"]}
                   for r in rows],
        **({"texts": text_rows} if text_rows else {}),
    }
