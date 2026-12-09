"""Paket Unggah manual, dialog unggah, mark-posted, dan riwayat unggahan (FR-025, FR-026, INT-13)."""

import re
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from klipin import app_settings
from klipin.api.errors import ApiError
from klipin.config import Config, get_config
from klipin.db.models import Channel, Clip, SourceStream, Upload, UploadAccount, utcnow

PLATFORMS = ("youtube", "tiktok", "instagram", "facebook")
PLATFORM_NAMES = {
    "youtube": "YouTube",
    "tiktok": "TikTok",
    "instagram": "Instagram",
    "facebook": "Facebook",
}
CAPTION_MAX_CHARS = {
    "youtube": 5000,
    "tiktok": 2000,
    "instagram": 2000,
    "facebook": 2000,
}
TITLE_MAX_CHARS = 100
MAX_HASHTAGS = 30
DEFAULT_MANUAL_UPLOAD_URLS = {
    "youtube": "https://studio.youtube.com",
    "tiktok": "https://www.tiktok.com/upload",
    "instagram": "https://www.instagram.com",
    "facebook": "https://business.facebook.com",
}
PLATFORM_DOMAINS = {
    "youtube": ("youtube.com", "youtu.be"),
    "tiktok": ("tiktok.com",),
    "instagram": ("instagram.com",),
    "facebook": ("facebook.com", "fb.watch"),
}
ACTIVE_UPLOAD_STATUSES = ("pending", "uploading", "uploaded")
HASHTAG_RE = re.compile(r"^#[^\s#]{1,49}$")
MSG_RENDER_FIRST = "Render klip dulu."


def _clip_or_404(session: Session, clip_id: int) -> Clip:
    clip = session.get(Clip, clip_id)
    if clip is None:
        raise ApiError(404, "NOT_FOUND", "Klip tidak ditemukan.")
    return clip


def _channel_name(session: Session, stream_id: int) -> str | None:
    stream = session.get(SourceStream, stream_id)
    if stream is None:
        return None
    if stream.channel_id is not None:
        ch = session.get(Channel, stream.channel_id)
        if ch is not None and ch.name:
            return ch.name
    return stream.title


def is_platform_configured(cfg: Config, platform: str) -> bool:
    if platform == "youtube":
        return bool(
            cfg.google_oauth_client_id
            and cfg.google_oauth_client_secret
            and cfg.google_oauth_client_secret.get_secret_value()
        )
    if platform == "tiktok":
        return bool(
            cfg.tiktok_client_key
            and cfg.tiktok_client_secret
            and cfg.tiktok_client_secret.get_secret_value()
        )
    if platform in ("instagram", "facebook"):
        return bool(
            cfg.meta_app_id
            and cfg.meta_app_secret
            and cfg.meta_app_secret.get_secret_value()
        )
    return False


def platform_auto_blockers(session: Session, cfg: Config, platform: str) -> list[str]:
    if not is_platform_configured(cfg, platform):
        return ["PLATFORM_NOT_CONFIGURED"]
    accounts = list(
        session.scalars(
            select(UploadAccount).where(
                UploadAccount.platform == platform,
                UploadAccount.account_status.in_(("connected", "needs_reauth")),
            )
        )
    )
    if any(a.account_status == "connected" for a in accounts):
        # Unggah otomatis (OAuth + adapter Publisher) tersedia mulai v1.1.
        return []
    if any(a.account_status == "needs_reauth" for a in accounts):
        return ["ACCOUNT_NEEDS_REAUTH"]
    return ["ACCOUNT_NOT_CONNECTED"]


def _auto_blocker_message(platform: str, blockers: list[str]) -> str:
    label = PLATFORM_NAMES[platform]
    if "PLATFORM_NOT_CONFIGURED" in blockers or "ACCOUNT_NOT_CONNECTED" in blockers:
        return f"Hubungkan akun {label} dulu untuk unggah otomatis."
    if "ACCOUNT_NEEDS_REAUTH" in blockers:
        return f"Koneksi {label} kedaluwarsa. Hubungkan ulang di Pengaturan."
    if "DURATION_EXCEEDS_LIMIT" in blockers:
        return f"Durasi klip melebihi batas {label}."
    if "FILE_TOO_LARGE" in blockers:
        return f"Ukuran file melebihi batas {label}."
    return f"Unggah otomatis ke {label} belum tersedia."


def _render_template(template: str, channel_name: str | None) -> str:
    rendered = template.strip()
    if rendered and channel_name:
        rendered = rendered.replace("{kanal}", channel_name).replace("{Kanal}", channel_name)
    return rendered


def format_caption_full(
    caption: str,
    hashtags: list[str],
    template: str = "",
    channel_name: str | None = None,
) -> str:
    rendered_tpl = _render_template(template, channel_name)
    parts = [p for p in (caption.strip(), " ".join(hashtags).strip(), rendered_tpl) if p]
    return "\n\n".join(parts)


def build_package(
    clip_id: int,
    platform: str,
    title: str | None,
    caption: str,
    hashtags: list[str],
    settings_map: dict[str, Any],
    home: Path,
    channel_name: str | None = None,
) -> dict[str, Any]:
    templates = settings_map.get("caption_templates") or {}
    urls = {**DEFAULT_MANUAL_UPLOAD_URLS, **(settings_map.get("manual_upload_urls") or {})}
    out_dir = app_settings.output_dir(home, settings_map.get("output_dir") or "output")
    return {
        "video_url": f"/api/v1/media/clips/{clip_id}/video?download=1",
        "srt_url": f"/api/v1/media/clips/{clip_id}/srt",
        "title": title if platform == "youtube" else None,
        "caption_full": format_caption_full(
            caption, hashtags, str(templates.get(platform) or ""), channel_name
        ),
        "upload_page_url": urls[platform],
        "output_folder": str(out_dir),
    }


def _fallback_drafts(clip: Clip, channel_name: str | None) -> dict[str, dict[str, Any]]:
    clip_title = (clip.title or f"Klip #{clip.id}").strip()
    base_caption = f"{clip_title} | Klip dari {channel_name}" if channel_name else clip_title
    out: dict[str, dict[str, Any]] = {}
    for platform in PLATFORMS:
        entry: dict[str, Any] = {
            "caption": base_caption[: CAPTION_MAX_CHARS[platform]],
            "hashtags": ["#shorts"] if platform == "youtube" else [],
            "edited": False,
        }
        if platform == "youtube":
            entry["title"] = clip_title[:TITLE_MAX_CHARS]
        out[platform] = entry
    return out


def effective_drafts(clip: Clip, channel_name: str | None) -> dict[str, dict[str, Any]]:
    base = _fallback_drafts(clip, channel_name)
    raw = clip.caption_drafts if isinstance(clip.caption_drafts, dict) else {}
    for platform in PLATFORMS:
        saved = raw.get(platform)
        if isinstance(saved, dict):
            base[platform] = {**base[platform], **saved}
    return base


def _upload_dict(
    upload: Upload,
    *,
    settings_map: dict[str, Any],
    home: Path,
    channel_name: str | None,
) -> dict[str, Any]:
    data: dict[str, Any] = {
        "id": upload.id,
        "clip_id": upload.clip_id,
        "platform": upload.platform,
        "mode": upload.mode,
        "status": upload.status,
        "title": upload.title,
        "caption": upload.caption,
        "hashtags": list(upload.hashtags or []),
        "visibility": upload.visibility,
        "external_post_id": upload.external_post_id,
        "external_url": upload.external_url,
        "posted_as_private": bool(upload.posted_as_private),
        "error_message": upload.error_message,
        "uploaded_at": upload.uploaded_at,
        "created_at": upload.created_at,
        "updated_at": upload.updated_at,
    }
    if upload.mode == "manual":
        data["package"] = build_package(
            upload.clip_id,
            upload.platform,
            upload.title,
            upload.caption,
            list(upload.hashtags or []),
            settings_map,
            home,
            channel_name,
        )
    return data


def validate_post_url(platform: str, external_url: str | None) -> str | None:
    if external_url is None or not external_url.strip():
        return None
    cleaned = external_url.strip()
    parsed = urlparse(cleaned)
    host = (parsed.hostname or "").lower()
    allowed = PLATFORM_DOMAINS[platform]
    matches = any(host == d or host.endswith("." + d) for d in allowed)
    if parsed.scheme != "https" or not host or not matches:
        msg = f"URL tidak sesuai platform {PLATFORM_NAMES[platform]}."
        raise ApiError(400, "VALIDATION_ERROR", msg, {"external_url": msg})
    return cleaned


def get_upload_dialog(session: Session, clip_id: int) -> dict[str, Any]:
    clip = _clip_or_404(session, clip_id)
    if clip.status != "rendered":
        raise ApiError(409, "INVALID_STATE", MSG_RENDER_FIRST)

    cfg = get_config()
    settings_map = app_settings.load_all(session)
    channel_name = _channel_name(session, clip.source_stream_id)
    file_bytes: int | None = None
    if clip.output_video_path:
        path = Path(clip.output_video_path)
        if path.is_file():
            file_bytes = path.stat().st_size

    existing_rows = list(
        session.scalars(
            select(Upload)
            .where(Upload.clip_id == clip.id, Upload.status.in_(ACTIVE_UPLOAD_STATUSES))
            .order_by(Upload.id.desc())
        )
    )
    by_platform: dict[str, Upload] = {}
    for row in existing_rows:
        by_platform.setdefault(row.platform, row)

    platforms_info: list[dict[str, Any]] = []
    for platform in PLATFORMS:
        blockers = platform_auto_blockers(session, cfg, platform)
        existing = by_platform.get(platform)
        existing_data = (
            _upload_dict(
                existing,
                settings_map=settings_map,
                home=cfg.klipin_home,
                channel_name=channel_name,
            )
            if existing is not None
            else None
        )
        limits: dict[str, int] = {"caption_max": CAPTION_MAX_CHARS[platform]}
        if platform == "youtube":
            limits["title_max"] = TITLE_MAX_CHARS
        platforms_info.append(
            {
                "platform": platform,
                "existing_upload": existing_data,
                "auto_available": len(blockers) == 0,
                "auto_blockers": blockers,
                "visibility_options": [],
                "forced_private": False,
                "limits": limits,
            }
        )

    raw_templates = settings_map.get("caption_templates") or {}
    caption_templates = {
        p: _render_template(str(raw_templates.get(p) or ""), channel_name) for p in PLATFORMS
    }
    manual_upload_urls = {
        **DEFAULT_MANUAL_UPLOAD_URLS,
        **(settings_map.get("manual_upload_urls") or {}),
    }

    return {
        "clip": {
            "id": clip.id,
            "title": clip.title,
            "status": clip.status,
            "duration_ms": _output_duration_ms(clip),
            "file_bytes": file_bytes,
            "subtitle_language": clip.subtitle_language,
        },
        "platforms": platforms_info,
        "caption_drafts": effective_drafts(clip, channel_name),
        "caption_templates": caption_templates,
        "manual_upload_urls": manual_upload_urls,
        "default_mode": settings_map.get("upload_default_mode") or "manual",
    }


def _output_duration_ms(clip: Clip) -> int:
    """Durasi file yang diunggah: dari Manifest Render (sudah termasuk intro/outro), bila ada."""
    manifest = clip.render_manifest
    if isinstance(manifest, dict):
        rendered = (manifest.get("output") or {}).get("duration_ms")
        if isinstance(rendered, int) and rendered > 0:
            return rendered
    return clip.end_ms - clip.start_ms - clip.cut_ms


def _validate_items(
    clip: Clip,
    raw_items: list[dict[str, Any]],
    drafts: dict[str, dict[str, Any]],
) -> tuple[list[dict[str, Any]], dict[str, str]]:
    prepared: list[dict[str, Any]] = []
    fields: dict[str, str] = {}

    for idx, raw in enumerate(raw_items):
        platform = str(raw["platform"])
        mode = str(raw.get("mode") or "manual")
        draft = drafts.get(platform) or {}
        label = PLATFORM_NAMES[platform]

        if platform == "youtube":
            title_val = raw.get("title") if raw.get("title") is not None else draft.get("title") or clip.title
            title_clean = str(title_val or "").strip()
            if not title_clean or len(title_clean) > TITLE_MAX_CHARS or "<" in title_clean or ">" in title_clean:
                fields[f"items[{idx}].title"] = "Judul wajib 1–100 karakter."
        else:
            title_clean = None

        raw_caption = raw.get("caption") if raw.get("caption") is not None else draft.get("caption") or ""
        caption_str = str(raw_caption)
        max_cap = CAPTION_MAX_CHARS[platform]
        if len(caption_str) > max_cap:
            fields[f"items[{idx}].caption"] = f"Caption melebihi batas {label} ({max_cap} karakter)."

        raw_tags = raw.get("hashtags") if raw.get("hashtags") is not None else draft.get("hashtags") or []
        tags = [str(t).strip() for t in raw_tags]
        if len(tags) > MAX_HASHTAGS:
            fields[f"items[{idx}].hashtags"] = f"Maksimal {MAX_HASHTAGS} hashtag."
        else:
            bad = next((t for t in tags if not HASHTAG_RE.match(t)), None)
            if bad is not None:
                fields[f"items[{idx}].hashtags"] = f"Hashtag tidak valid: {bad}"

        prepared.append(
            {
                "platform": platform,
                "mode": mode,
                "title": title_clean,
                "caption": caption_str,
                "hashtags": tags,
                "visibility": raw.get("visibility") if mode == "auto" else None,
            }
        )

    return prepared, fields


def create_uploads(session: Session, clip_id: int, raw_items: list[dict[str, Any]]) -> dict[str, Any]:
    """Buat Unggahan manual/otomatis secara all-or-nothing (FR-025, BR-007, BR-009, BR-013)."""
    clip = _clip_or_404(session, clip_id)
    if clip.status != "rendered":
        raise ApiError(409, "INVALID_STATE", MSG_RENDER_FIRST)

    cfg = get_config()
    settings_map = app_settings.load_all(session)
    channel_name = _channel_name(session, clip.source_stream_id)
    drafts = effective_drafts(clip, channel_name)

    prepared, fields = _validate_items(clip, raw_items, drafts)
    if fields:
        first_msg = next(iter(fields.values()))
        raise ApiError(400, "VALIDATION_ERROR", first_msg, fields)

    active_platforms = set(
        session.scalars(
            select(Upload.platform).where(
                Upload.clip_id == clip.id, Upload.status.in_(ACTIVE_UPLOAD_STATUSES)
            )
        )
    )
    seen_in_req: set[str] = set()
    for item in prepared:
        platform = item["platform"]
        if platform in active_platforms or platform in seen_in_req:
            msg = f"Klip ini sudah/sedang diunggah ke {PLATFORM_NAMES[platform]}."
            raise ApiError(409, "DUPLICATE_UPLOAD", msg)
        seen_in_req.add(platform)
        if item["mode"] == "auto":
            blockers = platform_auto_blockers(session, cfg, platform)
            raise ApiError(409, "AUTO_NOT_AVAILABLE", _auto_blocker_message(platform, blockers))

    created: list[Upload] = []
    next_drafts = dict(clip.caption_drafts) if isinstance(clip.caption_drafts, dict) else {}
    for item in prepared:
        upload = Upload(
            clip_id=clip.id,
            platform=item["platform"],
            mode=item["mode"],
            status="pending",
            title=item["title"],
            caption=item["caption"],
            hashtags=item["hashtags"],
            visibility=None,
        )
        session.add(upload)
        session.flush()
        created.append(upload)
        draft_entry: dict[str, Any] = {
            "caption": item["caption"],
            "hashtags": item["hashtags"],
            "edited": True,
        }
        if item["platform"] == "youtube" and item["title"] is not None:
            draft_entry["title"] = item["title"]
        next_drafts[item["platform"]] = draft_entry

    clip.caption_drafts = next_drafts
    clip.updated_at = utcnow()
    session.commit()
    for u in created:
        session.refresh(u)

    return {
        "uploads": [
            _upload_dict(u, settings_map=settings_map, home=cfg.klipin_home, channel_name=channel_name)
            for u in created
        ]
    }


def list_clip_uploads(session: Session, clip_id: int) -> dict[str, Any]:
    clip = _clip_or_404(session, clip_id)
    cfg = get_config()
    settings_map = app_settings.load_all(session)
    channel_name = _channel_name(session, clip.source_stream_id)
    rows = list(
        session.scalars(select(Upload).where(Upload.clip_id == clip.id).order_by(Upload.id))
    )
    return {
        "uploads": [
            _upload_dict(u, settings_map=settings_map, home=cfg.klipin_home, channel_name=channel_name)
            for u in rows
        ]
    }


def list_all_uploads(session: Session, statuses: list[str] | None, limit: int) -> dict[str, Any]:
    """Riwayat Unggahan lintas Klip, terbaru dulu, untuk Ringkasan (keputusan #85). Baca saja."""
    query = (
        select(Upload, Clip.title, Clip.source_stream_id, SourceStream.title)
        .join(Clip, Clip.id == Upload.clip_id)
        .join(SourceStream, SourceStream.id == Clip.source_stream_id)
    )
    if statuses:
        query = query.where(Upload.status.in_(statuses))
    total = session.scalar(select(func.count()).select_from(query.subquery()))
    rows = session.execute(query.order_by(Upload.id.desc()).limit(limit)).all()
    return {
        "items": [
            {
                "id": u.id,
                "clip_id": u.clip_id,
                "clip_title": clip_title,
                "source_stream_id": stream_id,
                "stream_title": stream_title,
                "platform": u.platform,
                "mode": u.mode,
                "status": u.status,
                "external_url": u.external_url,
                "uploaded_at": u.uploaded_at,
                "created_at": u.created_at,
            }
            for u, clip_title, stream_id, stream_title in rows
        ],
        "total": total,
    }


def mark_upload_posted(session: Session, upload_id: int, external_url: str | None) -> dict[str, Any]:
    """Tandai Unggahan manual pending sebagai uploaded (idempoten bila sudah uploaded)."""
    upload = session.get(Upload, upload_id)
    if upload is None:
        raise ApiError(404, "NOT_FOUND", "Unggahan tidak ditemukan.")
    if upload.mode != "manual":
        raise ApiError(409, "INVALID_STATE", "Hanya unggahan manual yang bisa ditandai diposting.")

    if upload.status != "uploaded":
        if upload.status != "pending":
            raise ApiError(409, "INVALID_STATE", "Status unggahan tidak bisa ditandai diposting.")
        clean_url = validate_post_url(upload.platform, external_url)
        now = utcnow()
        upload.status = "uploaded"
        upload.external_url = clean_url
        upload.uploaded_at = now
        upload.updated_at = now
        session.commit()
        session.refresh(upload)

    return {
        "id": upload.id,
        "clip_id": upload.clip_id,
        "platform": upload.platform,
        "mode": upload.mode,
        "status": upload.status,
        "external_url": upload.external_url,
        "uploaded_at": upload.uploaded_at,
    }


def delete_upload(session: Session, upload_id: int, *, confirm: bool = False) -> dict[str, Any]:
    """Batalkan Unggahan manual pending atau hapus riwayat uploaded/failed (BR-014)."""
    upload = session.get(Upload, upload_id)
    if upload is None:
        raise ApiError(404, "NOT_FOUND", "Unggahan tidak ditemukan.")
    if upload.mode == "auto" and upload.status in ("pending", "uploading"):
        raise ApiError(409, "INVALID_STATE", "Unggahan otomatis sedang berjalan. Batalkan Job dulu.")
    if upload.status == "uploaded" and not confirm:
        msg = "Konfirmasi penghapusan riwayat unggahan diperlukan."
        raise ApiError(400, "VALIDATION_ERROR", msg, {"confirm": msg})

    session.delete(upload)
    session.commit()
    return {"deleted": True}
