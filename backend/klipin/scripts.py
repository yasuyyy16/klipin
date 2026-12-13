"""Ide & naskah faceless (keputusan #98): simpan ide, tulis lewat LLM, tinjau, putuskan.

Status: `idea` → `review` (setelah ditulis) → `approved`/`rejected` → `review` (dibuka lagi).
Naskah `approved` dilanjutkan jadi video di `script_video.py` (keputusan #99).
"""

import re
import shutil
from dataclasses import asdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import structlog
from sqlalchemy import or_, select
from sqlalchemy import update as sql_update
from sqlalchemy.orm import Session

from klipin.api.errors import ApiError
from klipin.config import get_config
from klipin.db.models import Job, MediaAsset, Script, ScriptAnimation, utcnow
from klipin.providers.llm import (
    SceneDraft,
    ScriptDraft,
    ScriptInput,
    ScriptWriterError,
    ScriptWriterUnavailable,
    get_script_writer,
)

log = structlog.get_logger(__name__)

# Lebih lama dari dua percobaan LLM (90 detik); lewat dari ini server dianggap mati di tengah jalan.
WRITE_STALE = timedelta(minutes=5)
SCENE_KEYS = ("narration", "visual", "check", "suggestion")
FROM = {"approved": ("review",), "rejected": ("review",), "review": ("approved", "rejected")}

MSG_WRITING = "Naskah sedang ditulis AI. Tunggu sampai selesai."
MSG_PRODUCING = ("Suara atau video naskah ini sedang dibuat. Tunggu sampai selesai, atau batalkan "
                 "Job-nya di Antrean.")
MSG_LOCKED = "Naskah sudah diputuskan. Buka lagi untuk mengubahnya."
MSG_NO_SCENES = "Ide ini belum punya naskah."
MSG_CHECKS = "Selesaikan semua tanda cek fakta sebelum menyetujui naskah."
MSG_BAD_STATUS = "Keputusan ini tidak berlaku untuk status naskah sekarang."


def _stale_before() -> str:
    return (datetime.now(UTC) - WRITE_STALE).strftime("%Y-%m-%dT%H:%M:%SZ")


def _writing(script: Script) -> bool:
    return script.writing_since is not None and script.writing_since > _stale_before()


def get(session: Session, script_id: int) -> Script:
    script = session.get(Script, script_id)
    if script is None:
        raise ApiError(404, "NOT_FOUND", "Naskah tidak ditemukan.")
    return script


def get_idle(session: Session, script_id: int) -> Script:
    script = get(session, script_id)
    if _writing(script):
        raise ApiError(409, "INVALID_STATE", MSG_WRITING)
    if session.scalar(select(Job.id).where(Job.script_id == script_id,
                                           Job.status.in_(("queued", "running")))):
        raise ApiError(409, "INVALID_STATE", MSG_PRODUCING)
    return script


def script_dir(script_id: int) -> Path:
    """Folder kerja Naskah: suara per kalimat dan segmen render."""
    return get_config().klipin_home / "scripts" / str(int(script_id))


def serialize(script: Script) -> dict[str, Any]:
    keys = ("id", "topic", "notes", "language", "target_seconds", "status", "title", "scenes",
            "last_error", "rendered_at", "created_at", "updated_at")
    return {**{k: getattr(script, k) for k in keys}, "writing": _writing(script),
            "scenes": [{"asset_id": None, "animation_id": None, **scene} for scene in script.scenes]}


def list_scripts(session: Session) -> list[dict[str, Any]]:
    return [serialize(s) for s in session.scalars(select(Script).order_by(Script.id.desc()))]


def create(session: Session, values: dict[str, Any]) -> dict[str, Any]:
    script = Script(**values)
    session.add(script)
    session.commit()
    session.refresh(script)
    return serialize(script)


def check_visual(session: Session, asset_id: int | None) -> None:
    if asset_id is None:
        return
    asset = session.get(MediaAsset, asset_id)
    if asset is None:
        raise ApiError(404, "NOT_FOUND", "File gambar atau video tidak ditemukan.")
    if asset.kind == "audio":
        msg = "Pilih file gambar atau video, bukan audio."
        raise ApiError(400, "VALIDATION_ERROR", msg, {"asset_id": msg})


def update(session: Session, script_id: int, values: dict[str, Any]) -> dict[str, Any]:
    script = get_idle(session, script_id)
    if script.status in ("approved", "rejected"):
        raise ApiError(409, "INVALID_STATE", MSG_LOCKED)
    if script.status == "idea" and ("scenes" in values or "title" in values):
        raise ApiError(409, "INVALID_STATE", MSG_NO_SCENES)
    for scene in values.get("scenes") or []:
        check_visual(session, scene.get("asset_id"))
        if scene.get("animation_id") is not None:
            row = session.get(ScriptAnimation, scene["animation_id"])
            if row is None or row.script_id != script_id:
                raise ApiError(404, "NOT_FOUND", "Animasi adegan tidak ditemukan.")
    for key, value in values.items():
        setattr(script, key, value)
    session.commit()
    session.refresh(script)
    return serialize(script)


def delete(session: Session, script_id: int) -> None:
    """Hapus Naskah beserta suaranya. Video yang sudah jadi di folder hasil tidak ikut dihapus."""
    session.delete(get_idle(session, script_id))
    session.commit()
    shutil.rmtree(script_dir(script_id), ignore_errors=True)


def set_status(session: Session, script_id: int, status: str) -> dict[str, Any]:
    script = get_idle(session, script_id)
    if script.status not in FROM[status]:
        raise ApiError(409, "INVALID_STATE",
                       MSG_NO_SCENES if script.status == "idea" else MSG_BAD_STATUS)
    if status == "approved" and any(s["check"] and not s["resolved"] for s in script.scenes):
        raise ApiError(409, "INVALID_STATE", MSG_CHECKS)
    script.status = status
    session.commit()
    session.refresh(script)
    return serialize(script)


def _failure_message(detail: str) -> str:
    """Pesan untuk Pengguna dari `detail` adapter; isi balasan penyedia hanya masuk log."""
    if m := re.match(r"HTTP (\d{3})", detail):
        code = int(m[1])
        if code == 429:
            return ("Penyedia LLM membatasi jumlah permintaan (HTTP 429). "
                    "Tunggu sebentar, lalu coba lagi.")
        if code >= 500:
            return (f"Penyedia LLM sedang tidak bisa melayani (HTTP {code}). Kalau memakai proxy "
                    "seperti 9Router, cek rute modelnya di dashboard proxy, atau pilih model lain "
                    "di Pengaturan.")
        return (f"Penyedia LLM menolak permintaan (HTTP {code}). Cek API key, alamat endpoint, "
                "dan nama model di Pengaturan.")
    if re.fullmatch(r"\w+(Error|Timeout)", detail):
        return "Penyedia LLM tidak menjawab. Pastikan proxy atau internet aktif, lalu coba lagi."
    return "Balasan AI tidak bisa dipakai sebagai naskah. Coba lagi, atau ganti model di Pengaturan."


def write(session: Session, script_id: int, note: str = "") -> dict[str, Any]:
    """Tulis naskah dari ide, atau tulis ulang. Naskah lama tidak berubah bila LLM gagal."""
    script = get_idle(session, script_id)
    if script.status == "approved":
        raise ApiError(409, "INVALID_STATE", MSG_LOCKED)
    try:
        writer = get_script_writer(session.get_bind())
    except ScriptWriterUnavailable as exc:
        raise ApiError(409, "SECRET_MISSING", str(exc)) from exc

    started = utcnow()
    # UPDATE bersyarat: dua klik atau dua tab tidak bisa sama-sama mulai menulis.
    claimed = session.execute(
        sql_update(Script)
        .where(Script.id == script_id, Script.status != "approved",
               or_(Script.writing_since.is_(None), Script.writing_since <= _stale_before()))
        .values(writing_since=started, last_error=None))
    session.commit()  # kunci database dilepas sebelum menunggu LLM
    if claimed.rowcount == 0:
        raise ApiError(409, "INVALID_STATE", MSG_WRITING)
    session.refresh(script)  # isi terbaru: edit bisa masuk tepat sebelum kunci diambil
    current = None
    if script.scenes:
        current = ScriptDraft(script.title, [SceneDraft(**{k: s[k] for k in SCENE_KEYS})
                                             for s in script.scenes])
    inp = ScriptInput(script.topic, script.notes, script.language, script.target_seconds,
                      current, note)
    session.commit()

    result: dict[str, Any] = {}
    try:
        draft = writer.write(inp)
        result = {"title": draft.title or inp.topic[:100], "status": "review",
                  "scenes": [{**asdict(s), "resolved": False, "asset_id": None,
                              "animation_id": None}
                             for s in draft.scenes]}
    except ScriptWriterError as exc:
        log.warning("naskah gagal ditulis", script_id=script_id, detail=exc.detail)
        result = {"last_error": _failure_message(exc.detail)}
        raise ApiError(502, "UPSTREAM_ERROR", result["last_error"]) from exc
    finally:
        # Hanya pemegang kunci ini yang menulis hasil: kunci basi bisa sudah diambil yang lain.
        session.execute(
            sql_update(Script)
            .where(Script.id == script_id, Script.writing_since == started)
            .values(writing_since=None, **result))
        session.commit()
    return serialize(get(session, script_id))
