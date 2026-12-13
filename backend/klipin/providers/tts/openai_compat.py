"""Suara lewat endpoint `/audio/speech` ala OpenAI, mis. 9Router (edge-tts, google-tts)."""

import time
from collections.abc import Callable

import httpx
import structlog

from klipin.providers.llm.openai_compat import _error_detail, _normalize_base_url, _request
from klipin.providers.tts.base import Speaker, SpeakerError

log = structlog.get_logger(__name__)
TIMEOUT_S = 30.0
ATTEMPTS = 2
BACKOFF_S = 2.0


class OpenAICompatSpeaker(Speaker):
    def __init__(self, api_key: str, base_url: str, *, client: httpx.Client | None = None,
                 sleep: Callable[[float], None] = time.sleep) -> None:
        self._api_key = api_key
        self._url = f"{_normalize_base_url(base_url)}/audio/speech"
        self._client = client
        self._sleep = sleep

    def speak(self, text: str, voice: str) -> bytes:
        detail = ""
        for attempt in range(1, ATTEMPTS + 1):
            retryable = True
            try:
                resp = _request(self._client, "POST", self._url, api_key=self._api_key,
                                timeout_s=TIMEOUT_S, json_body={"model": voice, "input": text})
            except httpx.TransportError as exc:
                detail = type(exc).__name__
            else:
                if resp.status_code == 200:
                    kind = resp.headers.get("Content-Type", "")
                    if kind.startswith("audio/") and resp.content:
                        return resp.content
                    detail, retryable = f"balasan bukan audio ({kind[:60]})", False
                else:
                    detail = _error_detail(resp)
                    retryable = resp.status_code == 429 or resp.status_code >= 500
            log.warning("suara gagal dibuat", attempt=attempt, voice=voice, detail=detail)
            if not retryable:
                break
            if attempt < ATTEMPTS:
                self._sleep(BACKOFF_S)
        raise SpeakerError(detail)
