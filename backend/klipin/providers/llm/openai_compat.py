"""Adapter LLM OpenAI-Compatible (REST `/v1/chat/completions` & `/v1/models`).

Cocok untuk 9Router Proxy (`http://localhost:20128/v1`), Ollama, LM Studio, OpenRouter,
dan penyedia lain yang mengikuti skema Chat Completions OpenAI.
"""

import json
import random
import re
import time
from collections.abc import Callable
from typing import Any, TypeVar
from urllib.parse import urlparse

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

CONNECTION_TIMEOUT_S = 10.0

JUDGE_TIMEOUT_S = 60.0
JUDGE_MAX_TOKENS = 2048
JUDGE_BACKOFF_S = (2.0, 5.0, 10.0)
JUDGE_JITTER_S = 0.5
JUDGE_MAX_PARALLEL = 2
JUDGE_MAX_RETRY_AFTER_S = 30.0
JUDGE_VALIDATION_ATTEMPTS = 2

TRANSLATE_TIMEOUT_S = 20.0
TRANSLATE_MAX_TOKENS = 4096
TRANSLATE_BACKOFF_S = 1.0
TRANSLATE_MAX_RETRY_AFTER_S = 5.0

CAPTION_TIMEOUT_S = 25.0
CAPTION_MAX_TOKENS = 4096
CAPTION_BACKOFF_S = 1.0
CAPTION_MAX_RETRY_AFTER_S = 5.0

SCRIPT_TIMEOUT_S = 90.0
SCRIPT_MAX_TOKENS = 8192

SHORT_JITTER_S = 0.25
SHORT_MAX_ATTEMPTS = 2

MSG_BAD_BASE_URL = "URL endpoint LLM (Base URL) belum diisi atau tidak valid."
THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
T = TypeVar("T")


class OpenAICompatApiError(Exception):
    """Error aman (tanpa API key) saat memanggil endpoint OpenAI-compatible."""


class OpenAICompatAuthError(OpenAICompatApiError):
    """API key ditolak endpoint OpenAI-compatible (401/403)."""


class _TransientJudgeError(Exception):
    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class _HttpStatusJudgeError(Exception):
    def __init__(self, status_code: int) -> None:
        super().__init__(f"HTTP {status_code}")
        self.status_code = status_code


def _normalize_base_url(base_url: str | None) -> str:
    if not base_url:
        raise ValueError(MSG_BAD_BASE_URL)
    cleaned = base_url.strip().rstrip("/")
    parsed = urlparse(cleaned)
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(MSG_BAD_BASE_URL)
    return cleaned


def _system_with_schema(system_prompt: str, schema: dict[str, Any]) -> str:
    return (
        f"{system_prompt}\n\n"
        "Balas HANYA satu objek JSON valid sesuai skema berikut:\n"
        f"{json.dumps(schema, ensure_ascii=False)}"
    )


def _extract_json_text(text: str) -> str:
    cleaned = THINK_BLOCK_RE.sub("", text).strip()
    if cleaned.startswith("```"):
        lines = cleaned.splitlines()
        if len(lines) >= 2 and lines[-1].strip() == "```":
            cleaned = "\n".join(lines[1:-1]).strip()
    if cleaned and cleaned[0] not in "{[":
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start != -1 and end > start:
            cleaned = cleaned[start : end + 1]
    return cleaned


def _extract_choice_text(body: dict[str, Any]) -> tuple[str | None, str | None, str]:
    """Kembalikan `(text, finish_reason, refusal_reason)` dari respons Chat Completions."""
    choices = body.get("choices")
    if not isinstance(choices, list) or not choices:
        return None, None, "respons endpoint tidak memuat choices"

    choice = choices[0] if isinstance(choices[0], dict) else {}
    finish_reason = choice.get("finish_reason")
    message = choice.get("message") if isinstance(choice.get("message"), dict) else {}

    refusal = message.get("refusal")
    if refusal:
        return None, finish_reason, f"refusal:{str(refusal)[:120]}"
    if finish_reason == "content_filter":
        return None, finish_reason, "refusal:content_filter"

    content = message.get("content")
    if isinstance(content, str):
        raw = content
    elif isinstance(content, list):
        raw = "".join(
            part["text"]
            for part in content
            if isinstance(part, dict)
            and part.get("type") != "thinking"
            and isinstance(part.get("text"), str)
        )
    else:
        raw = ""
    return _extract_json_text(raw), finish_reason, ""


def _error_detail(resp: httpx.Response) -> str:
    try:
        body = resp.json()
    except ValueError:
        return f"HTTP {resp.status_code}"
    if isinstance(body, dict):
        err = body.get("error")
        if isinstance(err, dict):
            msg = str(err.get("message") or "")
            return f"HTTP {resp.status_code}: {msg[:180]}".strip(": ") if msg else f"HTTP {resp.status_code}"
        msg = body.get("message") or body.get("detail")
        if isinstance(msg, str) and msg:
            return f"HTTP {resp.status_code}: {msg[:180]}"
    return f"HTTP {resp.status_code}"


def _should_fallback_without_response_format(resp: httpx.Response) -> bool:
    if resp.status_code != 400:
        return False
    low = resp.text.casefold()
    return (
        "response_format" in low
        or "json_object" in low
        or (("unsupported" in low or "not supported" in low) and "model" not in low)
    )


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


def _headers(api_key: str) -> dict[str, str]:
    headers = {"Content-Type": "application/json"}
    stripped = api_key.strip()
    if stripped:
        headers["Authorization"] = f"Bearer {stripped}"
    return headers


def _request(
    client: httpx.Client | None,
    method: str,
    url: str,
    *,
    api_key: str,
    timeout_s: float,
    json_body: dict[str, Any] | None = None,
) -> httpx.Response:
    headers = _headers(api_key)
    if client is not None:
        return client.request(method, url, headers=headers, json=json_body, timeout=timeout_s)
    with httpx.Client(timeout=timeout_s) as own:
        return own.request(method, url, headers=headers, json=json_body)


def _post_chat(
    client: httpx.Client | None,
    *,
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    max_tokens: int,
    timeout_s: float,
) -> httpx.Response:
    clean_base = _normalize_base_url(base_url)
    url = f"{clean_base}/chat/completions"
    payload: dict[str, Any] = {
        "model": model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "max_tokens": max_tokens,
        "stream": False,
        "response_format": {"type": "json_object"},
    }
    resp = _request(client, "POST", url, api_key=api_key, timeout_s=timeout_s, json_body=payload)
    if _should_fallback_without_response_format(resp):
        fallback_payload = {k: v for k, v in payload.items() if k != "response_format"}
        return _request(
            client, "POST", url, api_key=api_key, timeout_s=timeout_s, json_body=fallback_payload
        )
    return resp


def _parse_response_body(resp: httpx.Response) -> dict[str, Any]:
    """Parse respons JSON atau gabungkan chunk SSE (`data: ...`) bila endpoint mengirim stream."""
    try:
        body = resp.json()
        if isinstance(body, dict):
            return body
    except ValueError:
        pass

    chunks: list[str] = []
    finish_reason: str | None = None
    refusal: str | None = None
    saw_sse = False
    for raw_line in resp.text.splitlines():
        line = raw_line.strip()
        if not line.startswith("data:"):
            continue
        data = line[5:].strip()
        if not data or data == "[DONE]":
            continue
        try:
            event = json.loads(data)
        except ValueError:
            continue
        if not isinstance(event, dict):
            continue
        saw_sse = True
        choices = event.get("choices")
        if not isinstance(choices, list) or not choices or not isinstance(choices[0], dict):
            continue
        choice = choices[0]
        if choice.get("finish_reason"):
            finish_reason = str(choice["finish_reason"])
        delta = choice.get("delta") if isinstance(choice.get("delta"), dict) else {}
        if not delta and isinstance(choice.get("message"), dict):
            delta = choice["message"]
        if delta.get("refusal"):
            refusal = str(delta["refusal"])
        content = delta.get("content")
        if isinstance(content, str):
            chunks.append(content)
        elif isinstance(content, list):
            for part in content:
                if (
                    isinstance(part, dict)
                    and part.get("type") != "thinking"
                    and isinstance(part.get("text"), str)
                ):
                    chunks.append(part["text"])
    if saw_sse and (chunks or finish_reason or refusal):
        msg: dict[str, Any] = {"role": "assistant", "content": "".join(chunks)}
        if refusal:
            msg["refusal"] = refusal
        return {"choices": [{"message": msg, "finish_reason": finish_reason}]}
    raise ValueError("respons endpoint bukan JSON")


def _parse_judge_body(body: dict[str, Any]) -> tuple[Judgement | None, str, str | None]:
    text, finish_reason, refusal = _extract_choice_text(body)
    if refusal:
        return None, refusal, refusal
    if finish_reason == "length":
        return None, "respons terpotong max_tokens", None
    try:
        return Judgement.model_validate(json.loads(text or "")), "", None
    except (ValueError, ValidationError) as exc:
        return None, f"respons tidak valid: {str(exc)[:200]}", None


class OpenAICompatJudge(HighlightJudge):
    """Adapter `judge_highlight` lewat endpoint Chat Completions OpenAI-compatible."""

    name = "openai_compat"
    max_parallel = JUDGE_MAX_PARALLEL

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str,
        *,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._api_key = api_key
        self.model = model
        self.base_url = base_url
        self._client = client
        self._sleep = sleep

    def _create(
        self, w: WindowInput, should_cancel: Callable[[], bool] | None
    ) -> dict[str, Any]:
        sys_prompt = _system_with_schema(
            anthropic_judge.SYSTEM_PROMPT, anthropic_judge.OUTPUT_SCHEMA
        )
        user_prompt = anthropic_judge.build_prompt(w)
        for attempt in range(len(JUDGE_BACKOFF_S) + 1):
            if should_cancel and should_cancel():
                raise JobCancelled
            try:
                resp = _post_chat(
                    self._client,
                    base_url=self.base_url,
                    api_key=self._api_key,
                    model=self.model,
                    system_prompt=sys_prompt,
                    user_prompt=user_prompt,
                    max_tokens=JUDGE_MAX_TOKENS,
                    timeout_s=JUDGE_TIMEOUT_S,
                )
            except ValueError as exc:
                raise JudgeUnavailable(
                    "Konfigurasi endpoint LLM tidak valid. Cek Base URL di Pengaturan. "
                    "Skor memakai Sinyal Audio dan Chat saja.",
                    str(exc),
                ) from exc
            except httpx.RequestError as exc:
                if attempt == len(JUDGE_BACKOFF_S):
                    raise _TransientJudgeError(type(exc).__name__) from exc
                if should_cancel and should_cancel():
                    raise JobCancelled from exc
                self._sleep(
                    _retry_delay(
                        None, JUDGE_BACKOFF_S[attempt], JUDGE_MAX_RETRY_AFTER_S, JUDGE_JITTER_S
                    )
                )
                continue

            if resp.status_code in (400, 401, 403, 404):
                raise JudgeUnavailable(
                    "Endpoint LLM menolak permintaan (API key, model, atau URL). Cek Pengaturan. "
                    "Skor memakai Sinyal Audio dan Chat saja.",
                    _error_detail(resp),
                )
            if resp.status_code == 429 or resp.status_code >= 500:
                if attempt == len(JUDGE_BACKOFF_S):
                    raise _TransientJudgeError(f"HTTP {resp.status_code}")
                if should_cancel and should_cancel():
                    raise JobCancelled
                self._sleep(
                    _retry_delay(
                        resp, JUDGE_BACKOFF_S[attempt], JUDGE_MAX_RETRY_AFTER_S, JUDGE_JITTER_S
                    )
                )
                continue
            if resp.status_code >= 400:
                raise _HttpStatusJudgeError(resp.status_code)

            try:
                return _parse_response_body(resp)
            except ValueError as exc:
                raise _TransientJudgeError(f"JSONDecodeError: {exc}") from exc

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
    base_url: str,
    api_key: str,
    model: str,
    system_prompt: str,
    user_prompt: str,
    max_tokens: int,
    timeout_s: float,
    backoff_s: float,
    max_retry_after_s: float,
    sleep: Callable[[float], None],
    parse_text: Callable[[str], tuple[T | None, str]],
    error_cls: (type[TranslationError] | type[CaptionWriterError] | type[ScriptWriterError]
                | type[AnimatorError] | type[SubtitleCheckError]),
    user_msg: str,
) -> T:
    """Panggil Chat Completions untuk tugas sinkron (`translate_lines`/`write_captions`)."""
    detail = ""
    for attempt in range(1, SHORT_MAX_ATTEMPTS + 1):
        try:
            resp = _post_chat(
                client,
                base_url=base_url,
                api_key=api_key,
                model=model,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                max_tokens=max_tokens,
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
            raise error_cls(user_msg, detail=_error_detail(resp))
        if resp.status_code == 429 or resp.status_code >= 500:
            detail = _error_detail(resp)
            if attempt < SHORT_MAX_ATTEMPTS:
                sleep(_retry_delay(resp, backoff_s, max_retry_after_s, SHORT_JITTER_S))
                continue
            raise error_cls(user_msg, detail=detail)
        if resp.status_code >= 400:
            raise error_cls(user_msg, detail=f"HTTP {resp.status_code}")

        try:
            body = _parse_response_body(resp)
        except ValueError:
            detail = "respons endpoint bukan JSON"
            continue

        text, finish_reason, refusal = _extract_choice_text(body)
        if refusal:
            raise error_cls(user_msg, detail=refusal)
        if finish_reason == "length":
            detail = "respons terpotong max_tokens"
            continue

        parsed, detail = parse_text(text or "")
        if parsed is not None:
            return parsed

    raise error_cls(user_msg, detail=detail)


class OpenAICompatTranslator(Translator):
    """Adapter terjemahan EN->ID lewat endpoint OpenAI-compatible."""

    name = "openai_compat"

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str,
        *,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._api_key = api_key
        self.model = model
        self.base_url = base_url
        self._client = client
        self._sleep = sleep

    def translate(self, inp: TranslateInput) -> list[str]:
        if not inp.lines:
            return []
        expected = len(inp.lines)
        sys_prompt = _system_with_schema(
            anthropic_translate.SYSTEM_PROMPT, anthropic_translate.OUTPUT_SCHEMA
        )
        return _call_short_task(
            client=self._client,
            base_url=self.base_url,
            api_key=self._api_key,
            model=self.model,
            system_prompt=sys_prompt,
            user_prompt=anthropic_translate.build_prompt(inp),
            max_tokens=TRANSLATE_MAX_TOKENS,
            timeout_s=TRANSLATE_TIMEOUT_S,
            backoff_s=TRANSLATE_BACKOFF_S,
            max_retry_after_s=TRANSLATE_MAX_RETRY_AFTER_S,
            sleep=self._sleep,
            parse_text=lambda txt: anthropic_translate.parse_translation_text(txt, expected),
            error_cls=TranslationError,
            user_msg=MSG_TRANSLATE_FAILED,
        )


class OpenAICompatCaptionWriter(CaptionWriter):
    """Adapter `write_captions` lewat endpoint OpenAI-compatible."""

    name = "openai_compat"

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str,
        *,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._api_key = api_key
        self.model = model
        self.base_url = base_url
        self._client = client
        self._sleep = sleep

    def write(self, inp: CaptionInput) -> dict[str, PlatformCaptionDraft]:
        if not inp.platforms:
            return {}
        schema = anthropic_captions.build_output_schema(inp.platforms)
        sys_prompt = _system_with_schema(anthropic_captions.SYSTEM_PROMPT, schema)
        return _call_short_task(
            client=self._client,
            base_url=self.base_url,
            api_key=self._api_key,
            model=self.model,
            system_prompt=sys_prompt,
            user_prompt=anthropic_captions.build_prompt(inp),
            max_tokens=CAPTION_MAX_TOKENS,
            timeout_s=CAPTION_TIMEOUT_S,
            backoff_s=CAPTION_BACKOFF_S,
            max_retry_after_s=CAPTION_MAX_RETRY_AFTER_S,
            sleep=self._sleep,
            parse_text=lambda txt: anthropic_captions.parse_captions_text(txt, inp.platforms),
            error_cls=CaptionWriterError,
            user_msg=MSG_CAPTION_FAILED,
        )


class OpenAICompatScriptWriter(ScriptWriter):
    """Adapter `write_script` lewat endpoint OpenAI-compatible."""

    name = "openai_compat"

    def __init__(
        self,
        api_key: str,
        model: str,
        base_url: str,
        *,
        client: httpx.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._api_key = api_key
        self.model = model
        self.base_url = base_url
        self._client = client
        self._sleep = sleep

    def write(self, inp: ScriptInput) -> ScriptDraft:
        return _call_short_task(
            client=self._client,
            base_url=self.base_url,
            api_key=self._api_key,
            model=self.model,
            system_prompt=_system_with_schema(
                anthropic_script.SYSTEM_PROMPT, anthropic_script.OUTPUT_SCHEMA
            ),
            user_prompt=anthropic_script.build_prompt(inp),
            max_tokens=SCRIPT_MAX_TOKENS,
            timeout_s=SCRIPT_TIMEOUT_S,
            backoff_s=CAPTION_BACKOFF_S,
            max_retry_after_s=CAPTION_MAX_RETRY_AFTER_S,
            sleep=self._sleep,
            parse_text=anthropic_script.parse_script_text,
            error_cls=ScriptWriterError,
            user_msg=MSG_SCRIPT_FAILED,
        )


class OpenAICompatSceneAnimator(SceneAnimator):
    """Adapter `animate_scene` lewat endpoint OpenAI-compatible."""

    name = "openai_compat"

    def __init__(self, api_key: str, model: str, base_url: str, *,
                 client: httpx.Client | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self._api_key = api_key
        self.model = model
        self.base_url = base_url
        self._client = client
        self._sleep = sleep

    def animate(self, inp: AnimationInput) -> AnimationSource:
        return _call_short_task(
            client=self._client,
            base_url=self.base_url,
            api_key=self._api_key,
            model=self.model,
            system_prompt=_system_with_schema(
                scene_animation.SYSTEM_PROMPT, scene_animation.OUTPUT_SCHEMA
            ),
            user_prompt=scene_animation.build_prompt(inp),
            max_tokens=scene_animation.MAX_TOKENS,
            timeout_s=scene_animation.TIMEOUT_S,
            backoff_s=CAPTION_BACKOFF_S,
            max_retry_after_s=CAPTION_MAX_RETRY_AFTER_S,
            sleep=self._sleep,
            parse_text=scene_animation.parse,
            error_cls=AnimatorError,
            user_msg="Animasi gagal dibuat.",
        )


class OpenAICompatSubtitleChecker(SubtitleChecker):
    """Adapter `check_subtitles` lewat endpoint OpenAI-compatible."""

    name = "openai_compat"

    def __init__(self, api_key: str, model: str, base_url: str, *,
                 client: httpx.Client | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self._api_key = api_key
        self.model = model
        self.base_url = base_url
        self._client = client
        self._sleep = sleep

    def check(self, inp: SubtitleCheckInput) -> list[WordFix]:
        return _call_short_task(
            client=self._client,
            base_url=self.base_url,
            api_key=self._api_key,
            model=self.model,
            system_prompt=_system_with_schema(
                subtitle_check.SYSTEM_PROMPT, subtitle_check.OUTPUT_SCHEMA
            ),
            user_prompt=subtitle_check.build_prompt(inp),
            max_tokens=subtitle_check.MAX_TOKENS,
            timeout_s=subtitle_check.TIMEOUT_S,
            backoff_s=TRANSLATE_BACKOFF_S,
            max_retry_after_s=TRANSLATE_MAX_RETRY_AFTER_S,
            sleep=self._sleep,
            parse_text=lambda body: subtitle_check.parse(body, inp.words),
            error_cls=SubtitleCheckError,
            user_msg=MSG_CHECK_FAILED,
        )


def _fetch_models_response(
    api_key: str,
    base_url: str | None,
    *,
    client: httpx.Client | None = None,
) -> httpx.Response:
    try:
        clean_base = _normalize_base_url(base_url)
    except ValueError as exc:
        raise OpenAICompatApiError("URL endpoint LLM (Base URL) belum diisi di Pengaturan.") from exc

    try:
        resp = _request(
            client,
            "GET",
            f"{clean_base}/models",
            api_key=api_key,
            timeout_s=CONNECTION_TIMEOUT_S,
        )
    except httpx.ConnectError as exc:
        raise OpenAICompatApiError(
            "Tidak dapat terhubung ke endpoint LLM. Pastikan proxy/server aktif dan URL benar."
        ) from exc
    except httpx.HTTPError as exc:
        raise OpenAICompatApiError(type(exc).__name__) from exc

    if resp.status_code < 400:
        return resp
    detail = _error_detail(resp)
    if resp.status_code in (401, 403):
        raise OpenAICompatAuthError(detail)
    raise OpenAICompatApiError(detail)


def list_models(
    api_key: str,
    base_url: str | None,
    *,
    client: httpx.Client | None = None,
) -> list[dict[str, str]]:
    """Ambil daftar model tersedia dari `GET {base_url}/models`."""
    resp = _fetch_models_response(api_key, base_url, client=client)
    try:
        body = resp.json()
    except ValueError as exc:
        raise OpenAICompatApiError("Respons daftar model endpoint bukan JSON valid.") from exc

    if isinstance(body, dict):
        if isinstance(body.get("data"), list):
            raw_items = body["data"]
        elif isinstance(body.get("models"), list):
            raw_items = body["models"]
        else:
            raw_items = []
    elif isinstance(body, list):
        raw_items = body
    else:
        raw_items = []

    models: list[dict[str, str]] = []
    seen: set[str] = set()
    for item in raw_items:
        if isinstance(item, str):
            model_id = item.strip()
            label = model_id
        elif isinstance(item, dict):
            raw_id = item.get("id") or item.get("name") or ""
            model_id = str(raw_id).strip()
            raw_label = item.get("display_name") or item.get("name") or model_id
            label = str(raw_label).strip() or model_id
        else:
            continue
        if not model_id or model_id in seen:
            continue
        seen.add(model_id)
        models.append({"id": model_id, "label": label})
    return models


def test_key(
    api_key: str,
    base_url: str | None,
    *,
    client: httpx.Client | None = None,
) -> None:
    """Tes koneksi ke endpoint OpenAI-compatible lewat `GET {base_url}/models`."""
    _fetch_models_response(api_key, base_url, client=client)
