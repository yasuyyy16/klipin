"""Adapter Anthropic Claude untuk `translate_lines` EN->ID (INT-05, FR-016)."""

import json
import random
import time
from collections.abc import Callable
from typing import Any

import anthropic
from pydantic import ValidationError

from klipin.providers.llm.base import (
    MSG_TRANSLATE_FAILED,
    TranslateInput,
    TranslationError,
    TranslationOutput,
    Translator,
)

MAX_TOKENS = 1024
EFFORT = "low"
TIMEOUT_S = 20.0
BACKOFF_S = 1.0
JITTER_S = 0.25
MAX_ATTEMPTS = 2  # maks. 2 percobaan per request sinkron (TC-034, timeout total < 45 detik)

SYSTEM_PROMPT = """Kamu menerjemahkan subtitle klip livestream ke Bahasa Indonesia.
Terjemahkan tiap baris di daftar `lines` secara alami dengan gaya santai sesuai ucapan livestream.

Aturan wajib:
- Pertahankan jumlah baris dan nomor indeks `i` yang persis sama, jangan menggabung atau memecah baris.
- Gunakan `context_before` dan `context_after` hanya untuk memahami konteks, jangan ikut diterjemahkan ke hasil.
- Balas hanya JSON sesuai skema dengan tiap `text` maksimal 300 karakter."""

OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "lines": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "i": {"type": "integer"},
                    "text": {"type": "string"},
                },
                "required": ["i", "text"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["lines"],
    "additionalProperties": False,
}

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


def build_prompt(inp: TranslateInput) -> str:
    payload = [{"i": item.i, "text": item.text} for item in inp.lines]
    parts = [f"Bahasa sumber: {inp.source_language or 'en'}"]
    if inp.context_before:
        parts.append("Konteks sebelum:\n" + "\n".join(inp.context_before[:2]))
    parts.append("Baris untuk diterjemahkan (JSON):\n" + json.dumps(payload, ensure_ascii=False))
    if inp.context_after:
        parts.append("Konteks sesudah:\n" + "\n".join(inp.context_after[:2]))
    return "\n\n".join(parts)


def parse_translation_text(text: str, expected_count: int) -> tuple[list[str] | None, str]:
    """Validasi JSON terjemahan terhadap skema dan indeks baris `0..expected_count-1`."""
    try:
        raw = json.loads(text)
        if isinstance(raw, list):
            raw = {"lines": raw}
        parsed = TranslationOutput.model_validate(raw)
    except (ValueError, ValidationError) as exc:
        return None, f"respons terjemahan tidak valid: {str(exc)[:200]}"

    if len(parsed.lines) != expected_count:
        return None, f"jumlah baris terjemahan {len(parsed.lines)} != {expected_count}"

    by_idx = {item.i: item.text.strip() for item in parsed.lines}
    if set(by_idx) != set(range(expected_count)):
        return None, "indeks baris terjemahan tidak sesuai"
    ordered = [by_idx[idx] for idx in range(expected_count)]
    if any(not txt for txt in ordered):
        return None, "baris terjemahan kosong"
    return ordered, ""


def parse_translation(message: Any, expected_count: int) -> tuple[list[str] | None, str]:
    """Kembalikan daftar teks terjemahan sesuai indeks `0..expected_count-1`, atau `(None, detail)`."""
    if message.stop_reason == "max_tokens":
        return None, "respons terjemahan terpotong max_tokens"
    text = next((b.text for b in message.content if getattr(b, "type", "") == "text"), "")
    return parse_translation_text(text, expected_count)


class AnthropicTranslator(Translator):
    """Adapter terjemahan EN->ID lewat Anthropic Messages API."""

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

    def translate(self, inp: TranslateInput) -> list[str]:
        if not inp.lines:
            return []
        detail = ""
        for attempt in range(1, MAX_ATTEMPTS + 1):
            try:
                message = self._client.messages.create(
                    model=self.model,
                    max_tokens=MAX_TOKENS,
                    system=SYSTEM_PROMPT,
                    messages=[{"role": "user", "content": build_prompt(inp)}],
                    output_config={
                        "effort": EFFORT,
                        "format": {"type": "json_schema", "schema": OUTPUT_SCHEMA},
                    },
                )
            except UNAVAILABLE as exc:
                raise TranslationError(
                    MSG_TRANSLATE_FAILED,
                    detail=f"{type(exc).__name__}: {getattr(exc, 'message', exc)}",
                ) from exc
            except TRANSIENT as exc:
                detail = f"{type(exc).__name__}"
                if attempt < MAX_ATTEMPTS:
                    self._sleep(BACKOFF_S + random.uniform(0, JITTER_S))
                    continue
                raise TranslationError(MSG_TRANSLATE_FAILED, detail=detail) from exc
            except anthropic.APIStatusError as exc:
                raise TranslationError(
                    MSG_TRANSLATE_FAILED, detail=f"HTTP {exc.status_code}"
                ) from exc

            if message.stop_reason == "refusal":
                raise TranslationError(MSG_TRANSLATE_FAILED, detail="refusal")

            translated, detail = parse_translation(message, len(inp.lines))
            if translated is not None:
                return translated

        raise TranslationError(MSG_TRANSLATE_FAILED, detail=detail)
