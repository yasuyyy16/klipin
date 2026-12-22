"""Saran kata salah dengar di subtitle Klip lewat LLM; tidak menyimpan apa pun (FR-016, K-108)."""

from concurrent.futures import ThreadPoolExecutor
from typing import Any

import structlog
from sqlalchemy import Connection, text
from sqlalchemy.orm import Session

from klipin import clips
from klipin.api.errors import ApiError
from klipin.db.models import Channel, SourceStream, SubtitleStyle
from klipin.providers.llm import (
    PARALLEL,
    SubtitleCheckError,
    SubtitleCheckerUnavailable,
    SubtitleCheckInput,
    get_subtitle_checker,
)
from klipin.providers.llm.base import failure_message
from klipin.subtitles.build import build_source_lines

log = structlog.get_logger(__name__)
BATCH_WORDS = 200
CONTEXT_WORDS = 150  # nama yang disebut di sekitar klip membantu AI mengenali salah dengar
CONTEXT_MS = 120_000


def _around(conn: Connection, stream_id: int, start_ms: int, end_ms: int) -> tuple[list[str], list[str]]:
    """Kata transkrip dekat sebelum dan sesudah Klip."""
    rows = conn.execute(text(
        "SELECT end_ms <= :a, word FROM transcript_words WHERE source_stream_id = :s "
        "AND start_ms >= :lo AND start_ms < :hi AND (end_ms <= :a OR start_ms >= :b) ORDER BY start_ms, id"),
        {"s": stream_id, "a": start_ms, "b": end_ms, "lo": start_ms - CONTEXT_MS, "hi": end_ms + CONTEXT_MS})
    before, after = [], []
    for is_before, word in rows:
        (before if is_before else after).append(word.strip())
    return before, after


def _spread(new: str, count: int) -> list[str]:
    """Bagi teks pengganti ke `count` kata: kelebihannya ikut kata terakhir, sisanya disembunyikan."""
    parts = new.split(maxsplit=count - 1)
    return parts + [""] * (count - len(parts))


def check_clip(session: Session, clip_id: int) -> dict[str, Any]:
    """Tanyakan kata yang mungkin salah dengar; yang dicek adalah teks yang tampil, setelah diedit."""
    clip = clips.get_clip(session, clip_id)
    stream = session.get(SourceStream, clip.source_stream_id)
    conn = session.connection()
    lines = build_source_lines(conn, clip, session.get(SubtitleStyle, clip.subtitle_style_id))
    words = [w for line in lines for w in line.words]
    if not words:
        return {"checked_words": 0, "suggestions": []}
    try:
        checker = get_subtitle_checker(session.get_bind())
    except SubtitleCheckerUnavailable as exc:
        raise ApiError(409, "SECRET_MISSING", str(exc)) from exc

    channel = session.get(Channel, stream.channel_id) if stream.channel_id else None
    before, after = _around(conn, stream.id, clip.start_ms, clip.end_ms)
    spoken = before + [w.text for w in words] + after
    firsts = range(0, len(words), BATCH_WORDS)
    batches = [SubtitleCheckInput(
        words=[w.text for w in words[a:a + BATCH_WORDS]],
        language=stream.detected_language or "id",
        stream_title=stream.title or "-",
        channel_name=channel.name if channel else None,
        context_before=" ".join(spoken[max(0, len(before) + a - CONTEXT_WORDS):len(before) + a]),
        context_after=" ".join(spoken[len(before) + min(a + BATCH_WORDS, len(words)):][:CONTEXT_WORDS]),
    ) for a in firsts]
    try:
        with ThreadPoolExecutor(PARALLEL, thread_name_prefix="subtitle-check") as pool:
            results = list(pool.map(checker.check, batches))
    except SubtitleCheckError as exc:
        log.warning("cek subtitle gagal", clip_id=clip_id, detail=exc.detail)
        raise ApiError(502, "UPSTREAM_ERROR", failure_message(exc.detail)) from exc

    suggestions = []
    for a, fixes in zip(firsts, results, strict=True):
        for fix in fixes:
            span = words[a + fix.first:a + fix.last + 1]
            suggestions.append({
                "words": [{"word_id": w.word_id, "original": w.text, "text": new}
                          for w, new in zip(span, _spread(fix.text, len(span)), strict=True)],
                "reason": fix.reason,
            })
    return {"checked_words": len(words), "suggestions": suggestions}
