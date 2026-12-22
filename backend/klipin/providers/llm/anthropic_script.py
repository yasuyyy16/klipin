"""Adapter Anthropic Claude untuk `write_script`, plus prompt & parser bersama (keputusan #98)."""

import json
import random
import time
from collections.abc import Callable
from typing import Any, TypeVar

import anthropic

from klipin.providers.llm import scene_animation, subtitle_check
from klipin.providers.llm.base import (
    AnimationInput,
    AnimationSource,
    AnimatorError,
    SceneAnimator,
    SceneDraft,
    ScriptDraft,
    ScriptInput,
    ScriptWriter,
    ScriptWriterError,
    SubtitleChecker,
    SubtitleCheckError,
    SubtitleCheckInput,
    WordFix,
)

T = TypeVar("T")

MAX_TOKENS = 8192
EFFORT = "low"
TIMEOUT_S = 90.0
BACKOFF_S = 1.0
JITTER_S = 0.25
MAX_ATTEMPTS = 2
WORDS_PER_SECOND = 2.5  # sama dengan perkiraan durasi di frontend/src/api/scripts.ts
TITLE_MAX = 100
SCENES_MAX = 40
TEXT_MAX = 1000

SYSTEM_PROMPT = """Kamu menulis naskah video pendek vertikal tanpa wajah: satu narator, gambar atau animasi di layar.

Aturan wajib:
- Pecah naskah menjadi adegan. `narration` = kalimat yang dibacakan narator. `visual` = apa yang tampil di layar, satu kalimat.
- Adegan pertama langsung masuk ke hal paling menarik, tanpa salam pembuka.
- Tulis seperti orang bicara: kalimat pendek, kata sehari-hari.
- Jumlah kata seluruh narasi mendekati target yang diberikan.
- Jangan mengarang angka, nama, kutipan, atau sumber.
- Bila narasi memuat fakta yang bisa salah atau tidak kamu yakini, isi `check` dengan alasan singkat dan `suggestion` dengan pengganti seluruh `narration` adegan itu yang lebih aman. Bila tidak ada, isi keduanya dengan string kosong.
- `check` dan `visual` memakai Bahasa Indonesia. `title`, `narration`, dan `suggestion` memakai bahasa naskah.
- `title` paling panjang 100 karakter.
- Balas hanya JSON valid sesuai skema."""

_SCENE_KEYS = ("narration", "visual", "check", "suggestion")
OUTPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "scenes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {k: {"type": "string"} for k in _SCENE_KEYS},
                "required": list(_SCENE_KEYS),
                "additionalProperties": False,
            },
        },
    },
    "required": ["title", "scenes"],
    "additionalProperties": False,
}


def build_prompt(inp: ScriptInput) -> str:
    parts = [
        f"Bahasa naskah: {'Inggris' if inp.language == 'en' else 'Indonesia'}",
        (f"Target durasi: {inp.target_seconds} detik, "
         f"sekitar {round(inp.target_seconds * WORDS_PER_SECOND)} kata narasi"),
        f"Topik: {inp.topic}",
    ]
    if inp.notes:
        parts.append(f"Arahan: {inp.notes}")
    if inp.current is not None:
        current = {"title": inp.current.title,
                   "scenes": [{"narration": s.narration, "visual": s.visual}
                              for s in inp.current.scenes]}
        parts.append("Naskah sekarang (JSON):\n" + json.dumps(current, ensure_ascii=False))
        parts.append("Tulis ulang naskah itu. Catatan perbaikan: "
                     + (inp.revision_note or "buat versi lain dengan sudut pandang berbeda"))
    return "\n\n".join(parts)


def _text(value: Any) -> str:
    return value.strip()[:TEXT_MAX] if isinstance(value, str) else ""


def parse_script_text(text_body: str) -> tuple[ScriptDraft | None, str]:
    """Validasi string JSON naskah; kembalikan `(draft, "")` atau `(None, detail)`."""
    try:
        raw = json.loads(text_body)
    except ValueError as exc:
        return None, f"JSON naskah tidak valid: {str(exc)[:180]}"
    items = raw.get("scenes") if isinstance(raw, dict) else None
    if not isinstance(items, list) or not 1 <= len(items) <= SCENES_MAX:
        return None, "daftar adegan kosong atau tidak valid"
    scenes: list[SceneDraft] = []
    for i, item in enumerate(items, start=1):
        fields = {k: _text(item.get(k)) for k in _SCENE_KEYS} if isinstance(item, dict) else {}
        if not fields.get("narration"):
            return None, f"narasi adegan {i} kosong"
        if not fields["check"]:
            fields["suggestion"] = ""
        scenes.append(SceneDraft(**fields))
    return ScriptDraft(title=_text(raw.get("title"))[:TITLE_MAX], scenes=scenes), ""


def _call(client: anthropic.Anthropic, *, model: str, system: str, prompt: str,
          schema: dict[str, Any], max_tokens: int, parse: Callable[[str], tuple[T | None, str]],
          error_cls: type[ScriptWriterError] | type[AnimatorError] | type[SubtitleCheckError],
          sleep: Callable[[float], None]) -> T:
    """Satu tugas sinkron dengan 2 percobaan; `error_cls(detail=...)` bila tetap gagal."""
    detail = ""
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            message = client.messages.create(
                model=model,
                max_tokens=max_tokens,
                system=system,
                messages=[{"role": "user", "content": prompt}],
                output_config={"effort": EFFORT,
                               "format": {"type": "json_schema", "schema": schema}},
            )
        except (anthropic.APIStatusError, anthropic.APIConnectionError) as exc:
            status = getattr(exc, "status_code", None)  # None = koneksi/timeout
            detail = f"HTTP {status}: {exc.message[:180]}" if status else type(exc).__name__
            transient = status is None or status == 429 or status >= 500
            if transient and attempt < MAX_ATTEMPTS:
                sleep(BACKOFF_S + random.uniform(0, JITTER_S))
                continue
            raise error_cls(detail=detail) from exc

        if message.stop_reason == "refusal":
            raise error_cls(detail="refusal")
        if message.stop_reason == "max_tokens":
            detail = "respons terpotong max_tokens"
            continue
        parsed, detail = parse(next((b.text for b in message.content if b.type == "text"), ""))
        if parsed is not None:
            return parsed
    raise error_cls(detail=detail)


class AnthropicScriptWriter(ScriptWriter):
    """Adapter `write_script` lewat Anthropic Messages API."""

    name = "anthropic"

    def __init__(self, api_key: str, model: str, *, client: anthropic.Anthropic | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.model = model
        self._client = client or anthropic.Anthropic(api_key=api_key, max_retries=0,
                                                     timeout=TIMEOUT_S)
        self._sleep = sleep

    def write(self, inp: ScriptInput) -> ScriptDraft:
        return _call(self._client, model=self.model, system=SYSTEM_PROMPT, prompt=build_prompt(inp),
                     schema=OUTPUT_SCHEMA, max_tokens=MAX_TOKENS, parse=parse_script_text,
                     error_cls=ScriptWriterError, sleep=self._sleep)


class AnthropicSceneAnimator(SceneAnimator):
    """Adapter `animate_scene` lewat Anthropic Messages API."""

    name = "anthropic"

    def __init__(self, api_key: str, model: str, *, client: anthropic.Anthropic | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.model = model
        self._client = client or anthropic.Anthropic(api_key=api_key, max_retries=0,
                                                     timeout=scene_animation.TIMEOUT_S)
        self._sleep = sleep

    def animate(self, inp: AnimationInput) -> AnimationSource:
        return _call(self._client, model=self.model, system=scene_animation.SYSTEM_PROMPT,
                     prompt=scene_animation.build_prompt(inp), schema=scene_animation.OUTPUT_SCHEMA,
                     max_tokens=scene_animation.MAX_TOKENS, parse=scene_animation.parse,
                     error_cls=AnimatorError, sleep=self._sleep)


class AnthropicSubtitleChecker(SubtitleChecker):
    """Adapter `check_subtitles` lewat Anthropic Messages API."""

    name = "anthropic"

    def __init__(self, api_key: str, model: str, *, client: anthropic.Anthropic | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self.model = model
        self._client = client or anthropic.Anthropic(api_key=api_key, max_retries=0,
                                                     timeout=subtitle_check.TIMEOUT_S)
        self._sleep = sleep

    def check(self, inp: SubtitleCheckInput) -> list[WordFix]:
        return _call(self._client, model=self.model, system=subtitle_check.SYSTEM_PROMPT,
                     prompt=subtitle_check.build_prompt(inp), schema=subtitle_check.OUTPUT_SCHEMA,
                     max_tokens=subtitle_check.MAX_TOKENS,
                     parse=lambda body: subtitle_check.parse(body, inp.words),
                     error_cls=SubtitleCheckError, sleep=self._sleep)
