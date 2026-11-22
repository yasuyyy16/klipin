"""Adapter Anthropic Claude untuk `write_captions` per platform (INT-05, FR-027)."""

import json
import random
import re
import time
from collections.abc import Callable
from typing import Any

import anthropic

from klipin.providers.llm.base import (
    MSG_CAPTION_FAILED,
    CaptionInput,
    CaptionWriter,
    CaptionWriterError,
    PlatformCaptionDraft,
    PlatformLimit,
)

MAX_TOKENS = 1024
EFFORT = "low"
TIMEOUT_S = 25.0
BACKOFF_S = 1.0
JITTER_S = 0.25
MAX_ATTEMPTS = 2
MIN_HASHTAGS = 3
MAX_HASHTAGS = 8

SYSTEM_PROMPT = """Kamu menulis draf caption media sosial untuk klip pendek livestream.
Sesuaikan gaya tiap platform (YouTube Shorts informatif dan ringkas, TikTok santai dan mengundang komentar, Instagram Reels rapi, Facebook akrab).

Aturan wajib:
- Gunakan bahasa sesuai Bahasa Tampil klip yang diberikan.
- Jangan mengarang fakta atau klaim menyesatkan yang tidak ada di transkrip.
- Setiap platform wajib punya 3 sampai 8 hashtag valid (diawali `#`, tanpa spasi).
- Untuk YouTube, sertakan `title` tanpa karakter `<` atau `>` dan dalam batas panjang.
- Patuhi batas panjang `caption_max` dan `title_max` masing-masing platform.
- Balas hanya JSON valid sesuai skema."""

TRANSIENT = (
    anthropic.RateLimitError,
    anthropic.InternalServerError,
    anthropic.APIConnectionError,
)
UNAVAILABLE = (
    anthropic.AuthenticationError,
    anthropic.PermissionDeniedError,
    anthropic.NotFoundError,
    anthropic.BadRequestError,
)
TAG_CLEAN_RE = re.compile(r"[^\w]", re.UNICODE)


def build_output_schema(platforms: list[PlatformLimit]) -> dict[str, Any]:
    props: dict[str, Any] = {}
    required: list[str] = []
    for lim in platforms:
        p_props: dict[str, Any] = {
            "caption": {"type": "string"},
            "hashtags": {"type": "array", "items": {"type": "string"}},
        }
        p_req = ["caption", "hashtags"]
        if lim.platform == "youtube":
            p_props["title"] = {"type": "string"}
            p_req = ["title", "caption", "hashtags"]
        props[lim.platform] = {
            "type": "object",
            "properties": p_props,
            "required": p_req,
            "additionalProperties": False,
        }
        required.append(lim.platform)
    return {
        "type": "object",
        "properties": props,
        "required": required,
        "additionalProperties": False,
    }


def build_prompt(inp: CaptionInput) -> str:
    limits_payload = [
        {
            "platform": lim.platform,
            "caption_max": lim.caption_max,
            **({"title_max": lim.title_max} if lim.title_max is not None else {}),
        }
        for lim in inp.platforms
    ]
    parts = [
        f"Bahasa Tampil: {inp.language or 'id'}",
        f"Judul Klip: {inp.title or '(belum ada)'}",
        f"Kanal: {inp.channel_name or '(tidak diketahui)'}",
        f"Kategori: {inp.category or 'lainnya'}",
        "Platform & batas panjang (JSON):\n" + json.dumps(limits_payload, ensure_ascii=False),
        "Transkrip Klip:\n" + (inp.transcript.strip() or "(transkrip kosong)"),
    ]
    return "\n\n".join(parts)


def _normalize_hashtags(raw: Any) -> list[str]:
    if not isinstance(raw, list):
        return []
    out: list[str] = []
    seen: set[str] = set()
    for item in raw:
        if not isinstance(item, str):
            continue
        cleaned = item.strip().lstrip("#")
        cleaned = TAG_CLEAN_RE.sub("", cleaned)
        if not cleaned:
            continue
        tag = f"#{cleaned[:49]}"
        key = tag.casefold()
        if key in seen:
            continue
        seen.add(key)
        out.append(tag)
        if len(out) >= MAX_HASHTAGS:
            break
    return out


def parse_captions_text(
    text_body: str,
    platforms: list[PlatformLimit],
) -> tuple[dict[str, PlatformCaptionDraft] | None, str]:
    """Validasi string JSON caption per platform; kembalikan `(drafts, "")` atau `(None, detail)`."""
    try:
        raw = json.loads(text_body)
    except ValueError as exc:
        return None, f"JSON caption tidak valid: {str(exc)[:180]}"
    if not isinstance(raw, dict):
        return None, "respons caption bukan objek JSON"

    drafts: dict[str, PlatformCaptionDraft] = {}
    for lim in platforms:
        entry = raw.get(lim.platform)
        if not isinstance(entry, dict):
            return None, f"platform {lim.platform} tidak ada di respons"
        raw_caption = entry.get("caption")
        if not isinstance(raw_caption, str) or not raw_caption.strip():
            return None, f"caption {lim.platform} kosong"
        caption = raw_caption.strip()[: lim.caption_max]
        tags = _normalize_hashtags(entry.get("hashtags"))
        if len(tags) < MIN_HASHTAGS:
            return None, f"jumlah hashtag {lim.platform} kurang dari {MIN_HASHTAGS}"
        title: str | None = None
        if lim.platform == "youtube":
            raw_title = entry.get("title")
            if not isinstance(raw_title, str) or not raw_title.strip():
                return None, "judul YouTube kosong"
            cleaned_title = raw_title.replace("<", "").replace(">", "").strip()
            max_len = lim.title_max or 100
            title = cleaned_title[:max_len]
            if not title:
                return None, "judul YouTube kosong setelah dibersihkan"
        drafts[lim.platform] = PlatformCaptionDraft(
            title=title,
            caption=caption,
            hashtags=tags,
        )
    return drafts, ""


def parse_captions(
    message: Any,
    platforms: list[PlatformLimit],
) -> tuple[dict[str, PlatformCaptionDraft] | None, str]:
    """Validasi JSON output per platform; kembalikan `(drafts, "")` atau `(None, detail)`."""
    if message.stop_reason == "max_tokens":
        return None, "respons caption terpotong max_tokens"
    text_body = next((b.text for b in message.content if getattr(b, "type", "") == "text"), "")
    return parse_captions_text(text_body, platforms)


class AnthropicCaptionWriter(CaptionWriter):
    """Adapter `write_captions` lewat Anthropic Messages API."""

    name = "anthropic"

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        client: anthropic.Anthropic | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self.model = model
        self._client = client or anthropic.Anthropic(
            api_key=api_key, max_retries=0, timeout=TIMEOUT_S
        )
        self._sleep = sleep

    def write(self, inp: CaptionInput) -> dict[str, PlatformCaptionDraft]:
        if not inp.platforms:
            return {}
        schema = build_output_schema(inp.platforms)
        prompt = build_prompt(inp)
        detail = ""
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                message = self._client.messages.create(
                    model=self.model,
                    max_tokens=MAX_TOKENS,
                    system=SYSTEM_PROMPT,
                    messages=[{"role": "user", "content": prompt}],
                    output_config={
                        "effort": EFFORT,
                        "format": {"type": "json_schema", "schema": schema},
                    },
                )
            except UNAVAILABLE as exc:
                raise CaptionWriterError(
                    MSG_CAPTION_FAILED,
                    detail=f"{type(exc).__name__}: {getattr(exc, 'message', exc)}",
                ) from exc
            except TRANSIENT as exc:
                detail = type(exc).__name__
                if attempt < MAX_ATTEMPTS:
                    self._sleep(BACKOFF_S + random.uniform(0, JITTER_S))
                    continue
                raise CaptionWriterError(MSG_CAPTION_FAILED, detail=detail) from exc
            except anthropic.APIStatusError as exc:
                raise CaptionWriterError(
                    MSG_CAPTION_FAILED, detail=f"HTTP {exc.status_code}"
                ) from exc

            if message.stop_reason == "refusal":
                raise CaptionWriterError(MSG_CAPTION_FAILED, detail="refusal")

            parsed, detail = parse_captions(message, inp.platforms)
            if parsed is not None:
                return parsed

        raise CaptionWriterError(MSG_CAPTION_FAILED, detail=detail)
