"""Unggahan `auto` untuk video faceless: caption dari Naskah, akun bawaan tiap platform (K-101)."""

from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.orm import Session

from klipin import script_video
from klipin.api.errors import ApiError
from klipin.config import get_config
from klipin.db.models import Job, Script, Upload, UploadAccount
from klipin.providers.llm import (
    CaptionInput,
    CaptionWriterError,
    CaptionWriterUnavailable,
    PlatformCaptionDraft,
    PlatformLimit,
    get_caption_writer,
)
from klipin.publishing import manual, oauth, registry

log = structlog.get_logger(__name__)
PLATFORMS = ("youtube", "tiktok")


def account_problem(session: Session, platform: str) -> str | None:
    """Alasan platform belum bisa dipakai, dicek sebelum video dibuat; None = siap."""
    label = manual.PLATFORM_NAMES[platform]
    if not registry.is_platform_configured(get_config(), platform):
        return f"Hubungkan akun {label} dulu di Pengaturan."
    accounts = oauth.active_accounts(session, platform)
    if not accounts:
        return f"Hubungkan akun {label} dulu di Pengaturan."
    if accounts[0].account_status == "needs_reauth":
        return f"Koneksi {label} kedaluwarsa. Hubungkan ulang di Pengaturan."
    return None


def latest(session: Session, script_id: int) -> dict[str, Upload]:
    """Unggahan terakhir per platform."""
    return {u.platform: u for u in session.scalars(
        select(Upload).where(Upload.script_id == script_id).order_by(Upload.id))}


def is_done(upload: Upload) -> bool:
    """Terposting, atau draf sudah sampai di platform dan menunggu Pengguna."""
    return upload.status == "uploaded" or (
        upload.mode == "manual" and upload.platform_publish_id is not None)


def _clean_title(*candidates: str | None) -> str:
    for text in candidates:
        title = (text or "").replace("<", "").replace(">", "").strip()[:manual.TITLE_MAX_CHARS]
        if title:
            return title
    return "Video"


def drafts(session: Session, script: Script, platforms: list[str]) -> dict[str, PlatformCaptionDraft]:
    """Caption dari LLM; bila gagal, judul naskah tanpa tagar supaya unggahan tidak tertahan."""
    fallback = {p: PlatformCaptionDraft(caption=script.title or script.topic, hashtags=[],
                                        title=script.title or script.topic) for p in platforms}
    inp = CaptionInput(
        transcript=" ".join(s["narration"] for s in script.scenes), title=script.title,
        channel_name=None, category="informatif", language=script.language,
        platforms=[PlatformLimit(platform=p, caption_max=manual.CAPTION_MAX_CHARS[p],
                                 title_max=manual.TITLE_MAX_CHARS if p == "youtube" else None)
                   for p in platforms])
    bind = session.get_bind()
    session.commit()  # kunci database dilepas sebelum menunggu LLM
    try:
        return {**fallback, **get_caption_writer(bind).write(inp)}
    except (CaptionWriterUnavailable, CaptionWriterError) as exc:
        log.warning("caption video faceless gagal, memakai judul", detail=exc.detail or str(exc))
        return fallback


def send(session: Session, script_id: int, platforms: list[str],
         visibility: dict[str, str | None]) -> None:
    """Antrekan unggahan untuk platform yang belum terkirim; yang gagal dibuatkan yang baru."""
    script = session.get(Script, script_id)
    if script is None or script_video.output_file(script, "output_video_path") is None:
        raise ApiError(409, "INVALID_STATE", "Video naskah ini belum dirender.")
    previous = latest(session, script_id)
    todo = [p for p in platforms if p not in previous or previous[p].status == "failed"]
    fresh = [p for p in todo if p not in previous]
    written = drafts(session, script, fresh) if fresh else {}
    for platform in todo:
        old = previous.get(platform)
        item: dict[str, Any] = {"platform": platform, "visibility": visibility.get(platform),
                                "account_id": old.upload_account_id if old else None}
        fields: dict[str, str] = {}
        manual._prepare_auto(session, get_config(), script, item, fields, platform)
        if fields:
            raise ApiError(400, "VALIDATION_ERROR", next(iter(fields.values())), fields)
        upload = Upload(script_id=script_id, platform=platform, mode="auto", status="pending",
                        visibility=item["visibility"], upload_account_id=item["account_id"])
        if old is not None:
            upload.title, upload.caption, upload.hashtags = old.title, old.caption, old.hashtags
            # Unggahan lama mungkin sudah diterima platform: adapter menanyakan sesinya dulu.
            if (script.rendered_at or "") <= old.created_at:
                upload.platform_publish_id = old.platform_publish_id
                upload.resumable_session_url = old.resumable_session_url
            old.resumable_session_url = None
        else:
            draft = written[platform]
            upload.caption = draft.caption[:manual.CAPTION_MAX_CHARS[platform]]
            upload.hashtags = [t for t in draft.hashtags
                               if manual.HASHTAG_RE.match(t)][:manual.MAX_HASHTAGS]
            if platform == "youtube":
                upload.title = _clean_title(draft.title, script.title, script.topic)
        session.add(upload)
        session.flush()
        session.add(Job(job_type="upload", upload_id=upload.id, is_heavy=0, status="queued"))
    session.commit()


def serialize(session: Session, script_id: int) -> list[dict[str, Any]]:
    out = []
    for upload in latest(session, script_id).values():
        account = session.get(UploadAccount, upload.upload_account_id) if upload.upload_account_id else None
        out.append({
            "id": upload.id, "platform": upload.platform, "status": upload.status,
            "account_name": account.display_name if account else None,
            "title": upload.title, "visibility": upload.visibility,
            "caption_full": manual.format_caption_full(upload.caption, list(upload.hashtags or []),
                                                       "", None),
            "draft_sent": upload.mode == "manual" and upload.status == "pending",
            "external_url": upload.external_url, "error_message": upload.error_message})
    return out
