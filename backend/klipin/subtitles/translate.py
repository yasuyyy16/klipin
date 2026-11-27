"""Terjemahan subtitle Klip EN->ID via LLM dengan cache `translated_lines` (FR-016, BR-008, INT-05)."""

from collections.abc import Callable
from typing import Any

import structlog
from sqlalchemy import Connection, Engine, text
from sqlalchemy.orm import Session

from klipin import clips
from klipin.api.errors import ApiError
from klipin.db.models import SourceStream, SubtitleStyle, utcnow
from klipin.providers.llm import (
    TranslateInput,
    TranslateLineInput,
    TranslationError,
    Translator,
    TranslatorUnavailable,
    get_translator,
)
from klipin.subtitles.build import build_source_lines

log = structlog.get_logger(__name__)
CONTEXT_LIMIT = 2
# Baris per permintaan LLM: keluaran adapter dibatasi (mis. 1024 token), jadi Klip panjang dipecah
BATCH_LINES = 20


def _neighbor_context(conn: Connection, stream_id: int, start_ms: int, end_ms: int) -> tuple[list[str], list[str]]:
    before_rows = conn.execute(
        text(
            "SELECT text FROM transcript_segments WHERE source_stream_id = :s "
            "AND end_ms <= :a ORDER BY start_ms DESC, id DESC LIMIT :n"
        ),
        {"s": stream_id, "a": start_ms, "n": CONTEXT_LIMIT},
    ).scalars().all()
    after_rows = conn.execute(
        text(
            "SELECT text FROM transcript_segments WHERE source_stream_id = :s "
            "AND start_ms >= :b ORDER BY start_ms ASC, id ASC LIMIT :n"
        ),
        {"s": stream_id, "b": end_ms, "n": CONTEXT_LIMIT},
    ).scalars().all()
    before = [t.strip() for t in reversed(before_rows) if t and t.strip()]
    after = [t.strip() for t in after_rows if t and t.strip()]
    return before, after


def translate_in_batches(
    translator: Translator,
    texts: list[str],
    *,
    source_language: str,
    context_before: list[str],
    context_after: list[str],
) -> list[str]:
    """Terjemahkan per `BATCH_LINES` baris; baris tetangga menjadi konteks tiap kelompok."""
    out: list[str] = []
    for first in range(0, len(texts), BATCH_LINES):
        batch = texts[first:first + BATCH_LINES]
        end = first + len(batch)
        out += translator.translate(TranslateInput(
            lines=[TranslateLineInput(i=i, text=line) for i, line in enumerate(batch)],
            source_language=source_language,
            context_before=texts[max(0, first - CONTEXT_LIMIT):first] or context_before,
            context_after=texts[end:end + CONTEXT_LIMIT] or context_after,
        ))
    return out


def translate_clip(
    session: Session,
    clip_id: int,
    *,
    target: str = "id",
    force: bool = False,
    factory: Callable[[Engine], Translator] | None = None,
) -> dict[str, Any]:
    """Terjemahkan baris subtitle asli Klip ke Bahasa Indonesia dan simpan ke `translated_lines`."""
    if target != "id":
        raise ApiError(400, "VALIDATION_ERROR", "Bahasa target hanya `id`.", {"target": "Tidak valid."})

    clip = clips.get_clip(session, clip_id)
    if clip.status == "rendering":
        raise ApiError(409, "INVALID_STATE", clips.MSG_LOCKED)

    stream = session.get(SourceStream, clip.source_stream_id)
    if (stream.detected_language or "id") == "id":
        raise ApiError(
            409,
            "INVALID_STATE",
            "Stream ini sudah berbahasa Indonesia; terjemahan tidak diperlukan.",
        )

    style = session.get(SubtitleStyle, clip.subtitle_style_id)
    warnings = (
        ["Terjemahan memakai mode kalimat"]
        if style is not None and style.mode == "word_highlight"
        else []
    )

    if not force and clip.translated_lines is not None:
        return {"translated_lines": clip.translated_lines, "mode": "sentence", "warnings": warnings}

    resolve = factory or get_translator
    try:
        translator = resolve(session.get_bind())
    except TranslatorUnavailable as exc:
        if clip.subtitle_language == "id":
            clip.subtitle_language = "source"
            clip.updated_at = utcnow()
            session.commit()
        raise ApiError(409, "SECRET_MISSING", str(exc)) from exc

    source_lines = build_source_lines(session.connection(), clip, style)
    if not source_lines:
        translated_rows: list[dict[str, Any]] = []
    else:
        before, after = _neighbor_context(
            session.connection(), clip.source_stream_id, clip.start_ms, clip.end_ms
        )
        try:
            translated_texts = translate_in_batches(
                translator,
                [line.text for line in source_lines],
                source_language=stream.detected_language or "en",
                context_before=before,
                context_after=after,
            )
        except TranslationError as exc:
            log.warning("terjemahan subtitle gagal", clip_id=clip_id, detail=exc.detail)
            if clip.subtitle_language == "id":
                clip.subtitle_language = "source"
                clip.updated_at = utcnow()
                session.commit()
            raise ApiError(502, "UPSTREAM_ERROR", str(exc)) from exc

        translated_rows = [
            {"start_ms": line.start_ms, "end_ms": line.end_ms, "text": txt}
            for line, txt in zip(source_lines, translated_texts, strict=True)
        ]

    clip.translated_lines = translated_rows
    if clip.status in ("rendered", "render_failed"):
        clip.status = "approved"
    clip.updated_at = utcnow()
    session.commit()
    return {"translated_lines": clip.translated_lines, "mode": "sentence", "warnings": warnings}
