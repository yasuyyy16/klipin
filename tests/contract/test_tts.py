"""Kontrak adapter suara (FR-033, K-99): endpoint `/audio/speech` ala OpenAI dan versi palsu."""

import httpx
import pytest

from klipin import secrets
from klipin.config import get_config
from klipin.db.models import Setting
from klipin.providers import tts
from klipin.providers.tts import SpeakerError, SpeakerUnavailable
from klipin.providers.tts.openai_compat import OpenAICompatSpeaker
from tests.conftest import log_text

BASE = "http://localhost:20128/v1"
KEY = "sk-rahasia-uji"
VOICE = "edge-tts/id-ID-ArdiNeural"
MP3 = httpx.Response(200, content=b"ID3mp3", headers={"Content-Type": "audio/mp3"})
BAD = httpx.Response(502, json={"error": {"message": "Bing TTS failed: 400"}})


def speaker(*answers):
    queue, seen = list(answers), []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        answer = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(answer, Exception):
            raise answer
        return answer

    client = httpx.Client(transport=httpx.MockTransport(handle))
    return OpenAICompatSpeaker(KEY, BASE, client=client, sleep=lambda _s: None), seen


def test_success_sends_voice_and_text():
    spk, seen = speaker(MP3)
    assert spk.speak("Halo.", VOICE) == b"ID3mp3"
    assert str(seen[0].url) == f"{BASE}/audio/speech"
    assert seen[0].headers["Authorization"] == f"Bearer {KEY}"
    assert b'"model":"' + VOICE.encode() in seen[0].content.replace(b": ", b":")


@pytest.mark.parametrize("first", [BAD, httpx.Response(429), httpx.ConnectError("mati"),
                                   httpx.ReadTimeout("lama")])
def test_transient_failure_retried_once(first):
    spk, seen = speaker(first, MP3)
    assert spk.speak("Halo.", VOICE) == b"ID3mp3"
    assert len(seen) == 2


@pytest.mark.parametrize(("answer", "calls", "detail"), [
    (BAD, 2, "HTTP 502"),
    (httpx.ReadTimeout("lama"), 2, "ReadTimeout"),
    (httpx.Response(401, json={"error": {"message": "key salah"}}), 1, "HTTP 401"),
    (httpx.Response(200, json={"ok": True}), 1, "bukan audio"),
    (httpx.Response(200, content=b"", headers={"Content-Type": "audio/mp3"}), 1, "bukan audio"),
])
def test_failure_reports_detail(answer, calls, detail):
    spk, seen = speaker(answer)
    with pytest.raises(SpeakerError) as err:
        spk.speak("Halo.", VOICE)
    assert detail in err.value.detail
    assert len(seen) == calls


def test_provider_body_logged_without_key(home):
    spk, _ = speaker(BAD)
    with pytest.raises(SpeakerError):
        spk.speak("Halo.", VOICE)
    logged = log_text(home)
    assert "Bing TTS failed" in logged
    assert KEY not in logged


def _configure(engine, monkeypatch, provider, base_url=BASE):
    from sqlalchemy.orm import Session
    monkeypatch.setenv("KLIPIN_PROVIDERS", "real")
    get_config.cache_clear()
    with Session(engine) as s:
        s.get(Setting, "llm_provider").value = provider
        s.get(Setting, "llm_base_url").value = base_url
        s.commit()


def test_only_openai_compat_gets_the_key(engine, home, memory_keyring, monkeypatch):
    secrets.set_secret("llm_api_key", KEY)
    _configure(engine, monkeypatch, "openai_compat")
    assert isinstance(tts.get_speaker(engine), OpenAICompatSpeaker)
    # key Anthropic/Gemini tidak boleh terkirim ke alamat proxy yang masih tersimpan
    _configure(engine, monkeypatch, "anthropic")
    with pytest.raises(SpeakerUnavailable, match="OpenAI-compatible"):
        tts.get_speaker(engine)


def test_missing_key_is_unavailable(engine, home, memory_keyring, monkeypatch):
    _configure(engine, monkeypatch, "openai_compat")
    with pytest.raises(SpeakerUnavailable):
        tts.get_speaker(engine)


def test_fake_speaker(engine, home, memory_keyring):
    secrets.set_secret("llm_api_key", KEY)
    spk = tts.get_speaker(engine)
    short, long = spk.speak("Halo.", VOICE), spk.speak("Halo dunia semuanya.", VOICE)
    assert short[:4] == b"RIFF" and len(long) > len(short)
    with pytest.raises(SpeakerError):
        spk.speak("Ini [gagal].", VOICE)
