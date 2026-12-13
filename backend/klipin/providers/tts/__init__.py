"""Penyedia suara narasi; memakai alamat dan key endpoint LLM OpenAI-compatible."""

from sqlalchemy import Engine

from klipin import secrets
from klipin.config import get_config
from klipin.providers.llm import MSG_NO_BASE_URL, SECRET, _resolve_llm_config
from klipin.providers.tts.base import (
    MSG_NO_KEY,
    MSG_PROVIDER,
    Speaker,
    SpeakerError,
    SpeakerUnavailable,
)
from klipin.providers.tts.fake import FakeSpeaker

__all__ = ["Speaker", "SpeakerError", "SpeakerUnavailable", "get_speaker"]


def get_speaker(engine: Engine) -> Speaker:
    key = secrets.get_secret(SECRET)
    if not key:
        raise SpeakerUnavailable(MSG_NO_KEY)
    if get_config().klipin_providers == "fake":
        return FakeSpeaker()
    provider, _, base_url = _resolve_llm_config(engine)
    if provider != "openai_compat":
        raise SpeakerUnavailable(MSG_PROVIDER)
    if not base_url:
        raise SpeakerUnavailable(MSG_NO_BASE_URL)
    from klipin.providers.tts.openai_compat import OpenAICompatSpeaker

    return OpenAICompatSpeaker(key, base_url)
