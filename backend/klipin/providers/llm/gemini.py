"""Adapter Google Gemini (AI Studio REST API v1beta) untuk seluruh tugas LLM.

Mendukung `judge_highlight`, `translate_lines`, `write_captions`, dan tes koneksi API key.
Autentikasi selalu lewat header `x-goog-api-key` (bukan query `?key=`).
"""

import json
import random
import re
import time
from collections.abc import Callable
from typing import Any, TypeVar

import httpx
from pydantic import ValidationError

from klipin.providers.llm import (
    anthropic_captions,
    anthropic_judge,
    anthropic_script,
    anthropic_translate,
    scene_animation,
    subtitle_check,
)
from klipin.providers.llm.base import (
    MSG_CAPTION_FAILED,
    MSG_CHECK_FAILED,
    MSG_SCRIPT_FAILED,
    MSG_TRANSLATE_FAILED,
    AnimationInput,
    AnimationSource,
    AnimatorError,
    CaptionInput,
    CaptionWriter,
    CaptionWriterError,
    HighlightJudge,
    Judgement,
    JudgeResult,
    JudgeUnavailable,
    PlatformCaptionDraft,
    SceneAnimator,
    ScriptDraft,
    ScriptInput,
    ScriptWriter,
    ScriptWriterError,
    SubtitleChecker,
    SubtitleCheckError,
    SubtitleCheckInput,
    TranslateInput,
    TranslationError,
    Translator,
    WindowInput,
    WordFix,
)
from klipin.worker.process import JobCancelled

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
CONNECTION_TIMEOUT_S = 10.0

JUDGE_TIMEOUT_S = 60.0
JUDGE_MAX_OUTPUT_TOKENS = 2048
JUDGE_BACKOFF_S = (2.0, 5.0, 10.0)
JUDGE_JITTER_S = 0.5
JUDGE_MAX_PARALLEL = 2
JUDGE_MAX_RETRY_AFTER_S = 30.0
JUDGE_VALIDATION_ATTEMPTS = 2

TRANSLATE_TIMEOUT_S = 20.0
TRANSLATE_MAX_OUTPUT_TOKENS = 4096
TRANSLATE_BACKOFF_S = 1.0
TRANSLATE_MAX_RETRY_AFTER_S = 5.0

CAPTION_TIMEOUT_S = 25.0
CAPTION_MAX_OUTPUT_TOKENS = 4096
CAPTION_BACKOFF_S = 1.0
CAPTION_MAX_RETRY_AFTER_S = 5.0

SCRIPT_TIMEOUT_S = 90.0
SCRIPT_MAX_OUTPUT_TOKENS = 8192

SHORT_JITTER_S = 0.25
SHORT_MAX_ATTEMPTS = 2

REFUSAL_FINISH_REASONS = {
    "SAFETY",
    "RECITATION",
    "BLOCKLIST",
    "PROHIBITED_CONTENT",
    "SPII",
    "IMAGE_SAFETY",
}
MODEL_ID_RE = re.compile(r"^[A-Za-z0-9._-]+$")
T = TypeVar("T")


class GeminiApiError(Exception):
    """Error aman (tanpa API key) saat berkomunikasi dengan Gemini API."""


class GeminiAuthError(GeminiApiError):
    """API key Gemini ditolak atau tidak valid."""


class _TransientJudgeError(Exception):
    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class _HttpStatusJudgeError(Exception):
    def __init__(self, status_code: int) -> None:
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


def _normalize_model(model: str) -> str:
    model_id = model.strip()
    if model_id.startswith("models/"):
        model_id = model_id.removeprefix("models/")
    if not model_id or not MODEL_ID_RE.fullmatch(model_id):
        raise ValueError("Nama model Gemini tidak valid.")
    return model_id


def _to_gemini_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Konversi JSON Schema menjadi subset OpenAPI uppercase milik Gemini `responseSchema`."""
    out: dict[str, Any] = {}
    schema_type = schema.get("type")
    if isinstance(schema_type, str):
        out["type"] = schema_type.upper()
    if "enum" in schema:
        out["enum"] = list(schema["enum"])
    if "required" in schema:
        out["required"] = list(schema["required"])
    props = schema.get("properties")
    if isinstance(props, dict):
        out["properties"] = {k: _to_gemini_schema(v) for k, v in props.items()}
    items = schema.get("items")
    if isinstance(items, dict):
        out["items"] = _to_gemini_schema(items)
    return out


def _strip_json_fences(text: str) -> str:
    stripped = text.strip()
    if stripped.startswith("```"):
        lines = stripped.splitlines()
        if len(lines) >= 2 and lines[-1].strip() == "```":
            stripped = "\n".join(lines[1:-1]).strip()
    return stripped


def _extract_candidate_text(body: dict[str, Any]) -> tuple[str | None, str | None, str]:
    """Kembalikan `(text, finish_reason, refusal_reason)` dengan melewati bagian `thought`."""
    prompt_feedback = body.get("promptFeedback")
    if isinstance(prompt_feedback, dict) and prompt_feedback.get("blockReason"):
        reason = prompt_feedback["blockReason"]
        return None, "BLOCKED", f"blocked:{reason}"

    candidates = body.get("candidates")
    if not isinstance(candidates, list) or not candidates:
        return None, None, "respons Gemini tidak memuat candidate"

    cand = candidates[0] if isinstance(candidates[0], dict) else {}
    finish_reason = cand.get("finishReason")
    if finish_reason in REFUSAL_FINISH_REASONS:
        return None, finish_reason, f"refusal:{finish_reason}"

    content = cand.get("content")
    parts = content.get("parts") if isinstance(content, dict) else None
    if not isinstance(parts, list):
        return "", finish_reason, ""

    texts = [
        part["text"]
        for part in parts
        if isinstance(part, dict)
        and part.get("thought") is not True
        and isinstance(part.get("text"), str)
    ]
    return _strip_json_fences("".join(texts)), finish_reason, ""


def _error_info(resp: httpx.Response) -> tuple[str, bool]:
    """Ekstrak `(detail_ringkas, is_auth_error)` dari respons error Gemini API."""
    try:
        body = resp.json()
    except ValueError:
        return f"HTTP {resp.status_code}", resp.status_code in (401, 403)

    err = body.get("error") if isinstance(body, dict) else None
    if not isinstance(err, dict):
        return f"HTTP {resp.status_code}", resp.status_code in (401, 403)

    code = err.get("code") or resp.status_code
    status = str(err.get("status") or "")
    message = str(err.get("message") or "")
    reasons = [
        d.get("reason", "")
        for d in (err.get("details") or [])
        if isinstance(d, dict)
    ]
    is_auth = resp.status_code in (401, 403) or (
        resp.status_code == 400
        and ("API_KEY_INVALID" in reasons or "api key" in message.casefold())
    )
    prefix = f"HTTP {code} {status}".strip()
    detail = f"{prefix}: {message[:180]}".strip(": ") if message else prefix
    return detail, is_auth


def _retry_delay(
    resp: httpx.Response | None,
    default_s: float,
    max_retry_after_s: float,
    jitter_s: float,
) -> float:
    if resp is not None:
        raw = resp.headers.get("Retry-After")
        if raw:
            try:
                parsed = float(raw.strip())
            except ValueError:
                parsed = 0.0
            if parsed > 0:
                return min(max(0.5, parsed), max_retry_after_s)
    return default_s + random.uniform(0, jitter_s)


def _request(
    client: httpx.Client | None,
    method: str,
    url: str,
    *,
    api_key: str,
    timeout_s: float,
    json_body: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
) -> httpx.Response:
    headers = {"x-goog-api-key": api_key}
    if client is not None:
        return client.request(
            method, url, headers=headers, json=json_body, params=params, timeout=timeout_s
        )
    with httpx.Client(timeout=timeout_s) as own:
        return own.request(method, url, headers=headers, json=json_body, params=params)


def _generate_content(
    client: httpx.Client | None,
    *,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    schema: dict[str, Any],
    max_output_tokens: int,
    timeout_s: float,
) -> httpx.Response:
    model_id = _normalize_model(model)
    payload = {
        "system_instruction": {"parts": [{"text": system_prompt}]},
        "contents": [{"role": "user", "parts": [{"text": user_prompt}]}],
        "generationConfig": {
            "responseMimeType": "application/json",
            "responseSchema": _to_gemini_schema(schema),
            "maxOutputTokens": max_output_tokens,
        },
    }
    url = f"{BASE_URL}/models/{model_id}:generateContent"
    return _request(client, "POST", url, api_key=api_key, timeout_s=timeout_s, json_body=payload)


def _parse_judge_body(body: dict[str, Any]) -> tuple[Judgement | None, str, str | None]:
    """Kembalikan `(judgement, detail, refusal_reason)` dari respons `generateContent`."""
    text, finish_reason, refusal = _extract_candidate_text(body)
    if refusal:
        return None, refusal, refusal
    if finish_reason == "MAX_TOKENS":
        return None, "respons terpotong MAX_TOKENS", None
    try:
        return Judgement.model_validate(json.loads(text or "")), "", None
    except (ValueError, ValidationError) as exc:
        return None, f"respons tidak valid: {str(exc)[:200]}", None


class GeminiJudge(HighlightJudge):
    """Adapter `judge_highlight` lewat Google Gemini API (`v1beta`)."""

    name = "gemini"
    max_parallel = JUDGE_MAX_PARALLEL

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._api_key = api_key
        self.model = model
        self._client = client
        self._sleep = sleep

    def _create(
        self, w: WindowInput, should_cancel: Callable[[], bool] | None
    ) -> dict[str, Any]:
        user_prompt = anthropic_judge.build_prompt(w)
        for attempt in range(len(JUDGE_BACKOFF_S) + 1):
            if should_cancel and should_cancel():
                raise JobCancelled
            try:
                resp = _generate_content(
                    self._client,
                    api_key=self._api_key,
                    model=self.model,
                    system_prompt=anthropic_judge.SYSTEM_PROMPT,
                    user_prompt=user_prompt,
                    schema=anthropic_judge.OUTPUT_SCHEMA,
                    max_output_tokens=JUDGE_MAX_OUTPUT_TOKENS,
                    timeout_s=JUDGE_TIMEOUT_S,
                )
            except ValueError as exc:
                raise JudgeUnavailable(
                    "LLM menolak permintaan (API key, model, atau izin). Cek Pengaturan. "
                    "Skor memakai Sinyal Audio dan Chat saja.",
                    str(exc),
                ) from exc
            except httpx.RequestError as exc:
                if attempt == len(JUDGE_BACKOFF_S):
                    raise _TransientJudgeError(type(exc).__name__) from exc
                if should_cancel and should_cancel():
                    raise JobCancelled from exc
                self._sleep(
                    _retry_delay(None, JUDGE_BACKOFF_S[attempt], JUDGE_MAX_RETRY_AFTER_S,
                                 JUDGE_JITTER_S)
                )
                continue

            if resp.status_code in (400, 401, 403, 404):
                detail, _ = _error_info(resp)
                raise JudgeUnavailable(
                    "LLM menolak permintaan (API key, model, atau izin). Cek Pengaturan. "
                    "Skor memakai Sinyal Audio dan Chat saja.",
                    detail,
                )
            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt == len(JUDGE_BACKOFF_S):
                    raise _TransientJudgeError(f"HTTP {resp.status_code}")
                if should_cancel and should_cancel():
                    raise JobCancelled
                self._sleep(
                    _retry_delay(resp, JUDGE_BACKOFF_S[attempt], JUDGE_MAX_RETRY_AFTER_S,
                                 JUDGE_JITTER_S)
                )
                continue
            if resp.status_code >= 400:
                raise _HttpStatusJudgeError(resp.status_code)

            try:
                body = resp.json()
            except ValueError as exc:
                raise _TransientJudgeError(f"JSONDecodeError: {exc}") from exc
            return body if isinstance(body, dict) else {}

        raise AssertionError("tidak tercapai")

    def judge(
        self, window: WindowInput, *, should_cancel: Callable[[], bool] | None = None
    ) -> JudgeResult:
        detail = ""
        for attempt in range(1, JUDGE_VALIDATION_ATTEMPTS + 1):
            try:
                body = self._create(window, should_cancel)
            except _TransientJudgeError as exc:
                return JudgeResult("failed", detail=exc.detail, attempts=attempt)
            except _HttpStatusJudgeError as exc:
                return JudgeResult("failed", detail=str(exc), attempts=attempt)

            judgement, detail, refusal = _parse_judge_body(body)
            if refusal:
                return JudgeResult("failed", detail=refusal, attempts=attempt)
            if judgement is not None:
                return JudgeResult("done", judgement, attempts=attempt)
        return JudgeResult("invalid", detail=detail, attempts=JUDGE_VALIDATION_ATTEMPTS)


def _call_short_task(
    *,
    client: httpx.Client | None,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    schema: dict[str, Any],
    max_output_tokens: int,
    timeout_s: float,
    backoff_s: float,
    max_retry_after_s: float,
    sleep: Callable[[float], None],
    parse_text: Callable[[str], tuple[T | None, str]],
    error_cls: type[Exception],
    user_msg: str,
) -> T:
    """Panggil Gemini untuk tugas sinkron berbatas waktu (`translate_lines`/`write_captions`)."""
    detail = ""
    for attempt in range(1, SHORT_MAX_ATTEMPTS + 1):
        try:
            resp = _generate_content(
                client,
                api_key=api_key,
                model=model,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                schema=schema,
                max_output_tokens=max_output_tokens,
                timeout_s=timeout_s,
            )
        except ValueError as exc:
            raise error_cls(user_msg, detail=str(exc)) from exc
        except httpx.RequestError as exc:
            detail = type(exc).__name__
            if attempt < SHORT_MAX_ATTEMPTS:
                sleep(_retry_delay(None, backoff_s, max_retry_after_s, SHORT_JITTER_S))
                continue
            raise error_cls(user_msg, detail=detail) from exc

        if resp.status_code in (400, 401, 403, 404):
            err_detail, _ = _error_info(resp)
            raise error_cls(user_msg, detail=err_detail)
        if resp.status_code == 429 or resp.status_code >= 500:
            detail, _ = _error_info(resp)
            if attempt < SHORT_MAX_ATTEMPTS:
                sleep(_retry_delay(resp, backoff_s, max_retry_after_s, SHORT_JITTER_S))
                continue
            raise error_cls(user_msg, detail=detail)
        if resp.status_code >= 400:
            raise error_cls(user_msg, detail=f"HTTP {resp.status_code}")

        try:
            body = resp.json()
        except ValueError:
            detail = "respons Gemini bukan JSON"
            continue
        if not isinstance(body, dict):
            detail = "respons Gemini tidak valid"
            continue

        text, finish_reason, refusal = _extract_candidate_text(body)
        if refusal:
            raise error_cls(user_msg, detail=refusal)
        if finish_reason == "MAX_TOKENS":
            detail = "respons terpotong MAX_TOKENS"
            continue

        parsed, detail = parse_text(text or "")
        if parsed is not None:
            return parsed

    raise error_cls(user_msg, detail=detail)


class GeminiTranslator(Translator):
    """Adapter terjemahan EN->ID lewat Google Gemini API."""

    name = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._api_key = api_key
        self.model = model
        self._client = client
        self._sleep = sleep

    def translate(self, inp: TranslateInput) -> list[str]:
        if not inp.lines:
            return []
        expected = len(inp.lines)
        return _call_short_task(
            client=self._client,
            api_key=self._api_key,
            model=self.model,
            system_prompt=anthropic_translate.SYSTEM_PROMPT,
            user_prompt=anthropic_translate.build_prompt(inp),
            schema=anthropic_translate.OUTPUT_SCHEMA,
            max_output_tokens=TRANSLATE_MAX_OUTPUT_TOKENS,
            timeout_s=TRANSLATE_TIMEOUT_S,
            backoff_s=TRANSLATE_BACKOFF_S,
            max_retry_after_s=TRANSLATE_MAX_RETRY_AFTER_S,
            sleep=self._sleep,
            parse_text=lambda txt: anthropic_translate.parse_translation_text(txt, expected),
            error_cls=TranslationError,
            user_msg=MSG_TRANSLATE_FAILED,
        )


class GeminiCaptionWriter(CaptionWriter):
    """Adapter `write_captions` lewat Google Gemini API."""

    name = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._api_key = api_key
        self.model = model
        self._client = client
        self._sleep = sleep

    def write(self, inp: CaptionInput) -> dict[str, PlatformCaptionDraft]:
        if not inp.platforms:
            return {}
        return _call_short_task(
            client=self._client,
            api_key=self._api_key,
            model=self.model,
            system_prompt=anthropic_captions.SYSTEM_PROMPT,
            user_prompt=anthropic_captions.build_prompt(inp),
            schema=anthropic_captions.build_output_schema(inp.platforms),
            max_output_tokens=CAPTION_MAX_OUTPUT_TOKENS,
            timeout_s=CAPTION_TIMEOUT_S,
            backoff_s=CAPTION_BACKOFF_S,
            max_retry_after_s=CAPTION_MAX_RETRY_AFTER_S,
            sleep=self._sleep,
            parse_text=lambda txt: anthropic_captions.parse_captions_text(txt, inp.platforms),
            error_cls=CaptionWriterError,
            user_msg=MSG_CAPTION_FAILED,
        )


class GeminiScriptWriter(ScriptWriter):
    """Adapter `write_script` lewat Google Gemini API."""

    name = "gemini"

    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._api_key = api_key
        self.model = model
        self._client = client
        self._sleep = sleep

    def write(self, inp: ScriptInput) -> ScriptDraft:
        return _call_short_task(
            client=self._client,
            api_key=self._api_key,
            model=self.model,
            system_prompt=anthropic_script.SYSTEM_PROMPT,
            user_prompt=anthropic_script.build_prompt(inp),
            schema=anthropic_script.OUTPUT_SCHEMA,
            max_output_tokens=SCRIPT_MAX_OUTPUT_TOKENS,
            timeout_s=SCRIPT_TIMEOUT_S,
            backoff_s=CAPTION_BACKOFF_S,
            max_retry_after_s=CAPTION_MAX_RETRY_AFTER_S,
            sleep=self._sleep,
            parse_text=anthropic_script.parse_script_text,
            error_cls=ScriptWriterError,
            user_msg=MSG_SCRIPT_FAILED,
        )


class GeminiSceneAnimator(SceneAnimator):
    """Adapter `animate_scene` lewat Google Gemini API."""

    name = "gemini"

    def __init__(self, api_key: str, model: str, *, client: httpx.Client | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self._api_key = api_key
        self.model = model
        self._client = client
        self._sleep = sleep

    def animate(self, inp: AnimationInput) -> AnimationSource:
        return _call_short_task(
            client=self._client,
            api_key=self._api_key,
            model=self.model,
            system_prompt=scene_animation.SYSTEM_PROMPT,
            user_prompt=scene_animation.build_prompt(inp),
            schema=scene_animation.OUTPUT_SCHEMA,
            max_output_tokens=scene_animation.MAX_TOKENS,
            timeout_s=scene_animation.TIMEOUT_S,
            backoff_s=CAPTION_BACKOFF_S,
            max_retry_after_s=CAPTION_MAX_RETRY_AFTER_S,
            sleep=self._sleep,
            parse_text=scene_animation.parse,
            error_cls=AnimatorError,
            user_msg="Animasi gagal dibuat.",
        )


class GeminiSubtitleChecker(SubtitleChecker):
    """Adapter `check_subtitles` lewat Google Gemini API."""

    name = "gemini"

    def __init__(self, api_key: str, model: str, *, client: httpx.Client | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self._api_key = api_key
        self.model = model
        self._client = client
        self._sleep = sleep

    def check(self, inp: SubtitleCheckInput) -> list[WordFix]:
        return _call_short_task(
            client=self._client,
            api_key=self._api_key,
            model=self.model,
            system_prompt=subtitle_check.SYSTEM_PROMPT,
            user_prompt=subtitle_check.build_prompt(inp),
            schema=subtitle_check.OUTPUT_SCHEMA,
            max_output_tokens=subtitle_check.MAX_TOKENS,
            timeout_s=subtitle_check.TIMEOUT_S,
            backoff_s=TRANSLATE_BACKOFF_S,
            max_retry_after_s=TRANSLATE_MAX_RETRY_AFTER_S,
            sleep=self._sleep,
            parse_text=lambda body: subtitle_check.parse(body, inp.words),
            error_cls=SubtitleCheckError,
            user_msg=MSG_CHECK_FAILED,
        )


def list_models(api_key: str, *, client: httpx.Client | None = None) -> list[dict[str, str]]:
    """Ambil daftar model Gemini yang mendukung `generateContent`."""
    try:
        resp = _request(
            client,
            "GET",
            f"{BASE_URL}/models",
            api_key=api_key,
            timeout_s=CONNECTION_TIMEOUT_S,
            params={"pageSize": 100},
        )
    except httpx.HTTPError as exc:
        raise GeminiApiError(type(exc).__name__) from exc

    if resp.status_code >= 400:
        detail, is_auth = _error_info(resp)
        if is_auth:
            raise GeminiAuthError(detail)
        raise GeminiApiError(detail)

    try:
        body = resp.json()
    except ValueError as exc:
        raise GeminiApiError("Respons daftar model Gemini bukan JSON valid.") from exc

    models: list[dict[str, str]] = []
    seen: set[str] = set()
    for m in (body.get("models") if isinstance(body, dict) else None) or []:
        if not isinstance(m, dict):
            continue
        methods = m.get("supportedGenerationMethods")
        if isinstance(methods, list) and "generateContent" not in methods:
            continue
        raw_name = str(m.get("name") or "").strip()
        model_id = raw_name.removeprefix("models/")
        if not model_id or model_id in seen:
            continue
        seen.add(model_id)
        label = str(m.get("displayName") or model_id).strip() or model_id
        models.append({"id": model_id, "label": label})
    return models


def test_key(api_key: str, *, client: httpx.Client | None = None) -> None:
    """Tes koneksi tanpa biaya token: `GET /v1beta/models?pageSize=1`."""
    try:
        resp = _request(
            client,
            "GET",
            f"{BASE_URL}/models",
            api_key=api_key,
            timeout_s=CONNECTION_TIMEOUT_S,
            params={"pageSize": 1},
        )
    except httpx.HTTPError as exc:
        raise GeminiApiError(type(exc).__name__) from exc

    if resp.status_code < 400:
        return
    detail, is_auth = _error_info(resp)
    if is_auth:
        raise GeminiAuthError(detail)
    raise GeminiApiError(detail)
