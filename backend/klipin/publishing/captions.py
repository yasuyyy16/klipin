"""Draf caption per platform berbasis LLM + cache & fallback template (FR-027)."""

from collections.abc import Callable
from typing import Any

import structlog
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from klipin import subtitles
from klipin.api.errors import ApiError
from klipin.db.models import SourceStream, utcnow
from klipin.providers.llm import (
    CaptionInput,
    CaptionWriter,
    CaptionWriterError,
    CaptionWriterUnavailable,
    PlatformLimit,
    get_caption_writer,
)
from klipin.providers.llm.base import MSG_CAPTION_FAILED
from klipin.publishing import manual

log = structlog.get_logger(__name__)


def _validate_draft_patch(
    platform: str,
    patch: dict[str, Any],
) -> dict[str, Any]:
    fields: dict[str, str] = {}
    cleaned: dict[str, Any] = {}

    if "title" in patch and patch["title"] is not None and platform == "youtube":
        title = str(patch["title"]).strip()
        if not (1 <= len(title) <= manual.TITLE_MAX_CHARS) or "<" in title or ">" in title:
            fields[f"{platform}.title"] = "Judul wajib 1-100 karakter tanpa < atau >."
        else:
            cleaned["title"] = title

    if "caption" in patch and patch["caption"] is not None:
        caption = str(patch["caption"])
        max_len = manual.CAPTION_MAX_CHARS[platform]
        if len(caption) > max_len:
            fields[f"{platform}.caption"] = (
                f"Caption melebihi batas {manual.PLATFORM_NAMES[platform]} ({max_len} karakter)."
            )
        else:
            cleaned["caption"] = caption

    if "hashtags" in patch and patch["hashtags"] is not None:
        raw_tags = patch["hashtags"]
        if not isinstance(raw_tags, list) or len(raw_tags) > manual.MAX_HASHTAGS:
            fields[f"{platform}.hashtags"] = f"Maksimal {manual.MAX_HASHTAGS} hashtag."
        else:
            tags: list[str] = []
            for item in raw_tags:
                tag = str(item).strip()
                if not manual.HASHTAG_RE.match(tag):
                    fields[f"{platform}.hashtags"] = f"Hashtag tidak valid: {tag}"
                    break
                tags.append(tag)
            if f"{platform}.hashtags" not in fields:
                cleaned["hashtags"] = tags

    if fields:
        first_msg = next(iter(fields.values()))
        raise ApiError(400, "VALIDATION_ERROR", first_msg, fields)
    return cleaned


def generate_captions(
    session: Session,
    clip_id: int,
    *,
    platforms: list[str],
    force: bool = False,
    writer_factory: Callable[[Engine], CaptionWriter] | None = None,
) -> dict[str, Any]:
    """Buat draf caption per platform via LLM; cache di `clips.caption_drafts` & fallback template."""
    clip = manual._clip_or_404(session, clip_id)
    stream = session.get(SourceStream, clip.source_stream_id)
    channel_name = manual._channel_name(session, clip.source_stream_id)

    ordered: list[str] = []
    for p in platforms:
        if p not in ordered:
            ordered.append(p)

    existing = dict(clip.caption_drafts) if isinstance(clip.caption_drafts, dict) else {}
    to_generate = (
        list(ordered)
        if force
        else [p for p in ordered if not isinstance(existing.get(p), dict)]
    )

    if not to_generate:
        return {"caption_drafts": manual.effective_drafts(clip, channel_name)}

    built = subtitles.build_subtitles(session.connection(), clip)
    transcript = " ".join(line.text for line in built.lines).strip()
    language = (
        "id"
        if clip.subtitle_language == "id"
        else ((stream.detected_language if stream is not None else None) or "id")
    )
    limits = [
        PlatformLimit(
            platform=p,
            caption_max=manual.CAPTION_MAX_CHARS[p],
            title_max=manual.TITLE_MAX_CHARS if p == "youtube" else None,
        )
        for p in to_generate
    ]
    inp = CaptionInput(
        transcript=transcript,
        title=clip.title,
        channel_name=channel_name,
        category=clip.category,
        language=language,
        platforms=limits,
    )

    try:
        writer = (writer_factory or get_caption_writer)(session.get_bind())
        generated = writer.write(inp)
    except (CaptionWriterUnavailable, CaptionWriterError) as exc:
        log.warning(
            "draf caption otomatis gagal, memakai template bawaan",
            clip_id=clip_id,
            platforms=to_generate,
            detail=exc.detail or str(exc),
        )
        return {
            "caption_drafts": manual.effective_drafts(clip, channel_name),
            "warning": MSG_CAPTION_FAILED,
        }

    next_drafts = dict(existing)
    for platform, draft in generated.items():
        entry: dict[str, Any] = {
            "caption": draft.caption[: manual.CAPTION_MAX_CHARS[platform]],
            "hashtags": list(draft.hashtags),
            "edited": False,
        }
        if platform == "youtube":
            entry["title"] = (
                draft.title or clip.title or f"Klip #{clip.id}"
            ).replace("<", "").replace(">", "").strip()[: manual.TITLE_MAX_CHARS]
        next_drafts[platform] = entry

    clip.caption_drafts = next_drafts
    clip.updated_at = utcnow()
    session.commit()
    return {"caption_drafts": manual.effective_drafts(clip, channel_name)}


def patch_captions(
    session: Session,
    clip_id: int,
    updates: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Simpan hasil edit Pengguna pada draf caption dengan `edited = True` (FR-027)."""
    if not updates:
        raise ApiError(400, "VALIDATION_ERROR", "Minimal satu platform harus diisi.")

    clip = manual._clip_or_404(session, clip_id)
    channel_name = manual._channel_name(session, clip.source_stream_id)
    effective = manual.effective_drafts(clip, channel_name)
    next_drafts = dict(clip.caption_drafts) if isinstance(clip.caption_drafts, dict) else {}

    for platform, patch in updates.items():
        if platform not in manual.PLATFORMS:
            raise ApiError(
                400,
                "VALIDATION_ERROR",
                f"Platform tidak dikenal: {platform}",
                {platform: "Platform tidak valid."},
            )
        cleaned = _validate_draft_patch(platform, patch)
        base = dict(effective[platform])
        base.update(cleaned)
        base["edited"] = True
        next_drafts[platform] = base

    clip.caption_drafts = next_drafts
    clip.updated_at = utcnow()
    session.commit()
    return {"caption_drafts": manual.effective_drafts(clip, channel_name)}
