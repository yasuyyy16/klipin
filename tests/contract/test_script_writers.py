"""Kontrak adapter `write_script` (keputusan #98): Anthropic, Gemini, OpenAI-compatible, palsu."""

import json

import anthropic
import httpx2
import pytest

from klipin import secrets
from klipin.config import get_config
from klipin.providers import llm
from klipin.providers.llm import anthropic_script, gemini, openai_compat
from klipin.providers.llm.base import (
    MSG_SCRIPT_NO_KEY,
    MSG_SCRIPT_NO_MODEL,
    CaptionInput,
    CaptionWriterError,
    PlatformLimit,
    SceneDraft,
    ScriptDraft,
    ScriptInput,
    ScriptWriterError,
    ScriptWriterUnavailable,
)
from tests.contract import test_anthropic_translate as anthropic_kit
from tests.contract import test_gemini as gemini_kit
from tests.contract import test_openai_compat as compat_kit

INPUT = ScriptInput(topic="Kenapa langit biru", notes="untuk anak SD", language="id",
                    target_seconds=60)
SCENES = [
    {"narration": "Langit biru karena hamburan cahaya.", "visual": "Langit siang", "check": "",
     "suggestion": ""},
    {"narration": "Cahaya biru 10 kali lebih terhambur.", "visual": "Prisma",
     "check": "Angka 10 kali perlu sumber.", "suggestion": "Cahaya biru lebih mudah terhambur."},
]
VALID = {"title": "Rahasia langit biru", "scenes": SCENES}
EXPECTED = ScriptDraft(title="Rahasia langit biru", scenes=[SceneDraft(**s) for s in SCENES])


def _anthropic_body(payload) -> dict:
    body = anthropic_kit.fixture("translate_success")
    body["content"] = [{"type": "text", "text": json.dumps(payload)}]
    return body


def _writers(status_bodies, sleep=lambda _s: None):
    """Tiga adapter sungguhan di atas antrean respons `(status, payload|error)` yang sama."""
    def bodies(wrap):
        return [(s, wrap(b) if s == 200 else b) for s, b in status_bodies]

    a_srv = anthropic_kit.Server(*bodies(_anthropic_body))
    client = anthropic.Anthropic(
        api_key="sk-uji", max_retries=0,
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(a_srv)))
    g_srv = gemini_kit.MockServer(*bodies(gemini_kit._ok_body))
    c_srv = compat_kit.MockServer(*bodies(compat_kit._chat_ok))
    return [
        (anthropic_script.AnthropicScriptWriter("k", "m", client=client, sleep=sleep), a_srv),
        (gemini.GeminiScriptWriter("k", "m", client=gemini_kit._client(g_srv), sleep=sleep), g_srv),
        (openai_compat.OpenAICompatScriptWriter("k", "m", compat_kit.BASE,
                                                client=compat_kit._client(c_srv), sleep=sleep), c_srv),
    ]


def test_valid_script_parsed_by_every_adapter():
    for writer, srv in _writers([(200, VALID)]):
        assert writer.write(INPUT) == EXPECTED, writer.name
        assert len(srv.requests) == 1


def test_invalid_answer_retried_once():
    for writer, srv in _writers([(200, {"title": "x", "scenes": []}), (200, VALID)]):
        assert writer.write(INPUT) == EXPECTED, writer.name
        assert len(srv.requests) == 2


def test_invalid_twice_fails():
    for writer, srv in _writers([(200, {"title": "x", "scenes": []})]):
        with pytest.raises(ScriptWriterError):
            writer.write(INPUT)
        assert len(srv.requests) == 2, writer.name


def test_503_retried_once_then_fails_with_upstream_reason():
    error = {"error": {"type": "api_error", "message": "rute model menunggu konfirmasi"}}
    for writer, srv in _writers([(503, error)]):
        with pytest.raises(ScriptWriterError) as e:
            writer.write(INPUT)
        assert len(srv.requests) == 2, writer.name
        assert e.value.detail.startswith("HTTP 503"), writer.name
        assert "menunggu konfirmasi" in e.value.detail, writer.name


def test_401_fails_fast():
    error = {"error": {"type": "authentication_error", "message": "bad key"}}
    for writer, srv in _writers([(401, error)]):
        with pytest.raises(ScriptWriterError) as e:
            writer.write(INPUT)
        assert len(srv.requests) == 1, writer.name
        assert e.value.detail.startswith("HTTP 401"), writer.name


def test_caption_503_detail_keeps_upstream_reason():
    """Sebab 503 dulu hilang dari log karena isi balasan dibuang."""
    error = {"error": {"message": "rute model menunggu konfirmasi"}}
    inp = CaptionInput(transcript="t", title=None, channel_name=None, category=None, language="id",
                       platforms=[PlatformLimit(platform="tiktok", caption_max=100)])
    g = gemini.GeminiCaptionWriter("k", "m", sleep=lambda _s: None,
                                   client=gemini_kit._client(gemini_kit.MockServer((503, error))))
    c = openai_compat.OpenAICompatCaptionWriter(
        "k", "m", compat_kit.BASE, sleep=lambda _s: None,
        client=compat_kit._client(compat_kit.MockServer((503, error))))
    for writer in (g, c):
        with pytest.raises(CaptionWriterError) as e:
            writer.write(inp)
        assert "menunggu konfirmasi" in e.value.detail


def test_prompt_carries_idea_target_and_revision():
    prompt = anthropic_script.build_prompt(INPUT)
    assert "Kenapa langit biru" in prompt and "untuk anak SD" in prompt
    assert "60 detik" in prompt and "150 kata" in prompt
    revised = anthropic_script.build_prompt(ScriptInput(
        topic="T", notes="", language="en", target_seconds=30,
        current=EXPECTED, revision_note="lebih lucu"))
    assert "lebih lucu" in revised and "Rahasia langit biru" in revised
    assert "Cahaya biru 10 kali" in revised


@pytest.mark.parametrize("scenes", [
    [], [{"narration": "  ", "visual": "v", "check": "", "suggestion": ""}],
    [{"visual": "v"}], "bukan daftar",
])
def test_parse_rejects_unusable_scenes(scenes):
    parsed, detail = anthropic_script.parse_script_text(json.dumps({"title": "T", "scenes": scenes}))
    assert parsed is None and detail


def test_suggestion_without_check_is_dropped():
    parsed, _ = anthropic_script.parse_script_text(json.dumps({"title": "T", "scenes": [
        {"narration": "a", "visual": "", "check": "", "suggestion": "b"}]}))
    assert parsed.scenes == [SceneDraft(narration="a", visual="", check="", suggestion="")]


def test_get_script_writer_selection(engine, home, memory_keyring, monkeypatch):
    with pytest.raises(ScriptWriterUnavailable, match=MSG_SCRIPT_NO_KEY):
        llm.get_script_writer(engine)
    secrets.set_secret("llm_api_key", "sk-uji-12345678")
    assert isinstance(llm.get_script_writer(engine), llm.FakeScriptWriter)

    monkeypatch.setenv("KLIPIN_PROVIDERS", "real")
    get_config.cache_clear()
    with pytest.raises(ScriptWriterUnavailable, match=MSG_SCRIPT_NO_MODEL):
        llm.get_script_writer(engine)
    with engine.begin() as conn:
        conn.exec_driver_sql("""UPDATE settings SET value = '{"write_script": "m"}'
                             WHERE key = 'llm_models'""")
        conn.exec_driver_sql("""UPDATE settings SET value = '"http://localhost:1/v1"'
                             WHERE key = 'llm_base_url'""")
    for provider, cls in (("anthropic", anthropic_script.AnthropicScriptWriter),
                          ("gemini", gemini.GeminiScriptWriter),
                          ("openai_compat", openai_compat.OpenAICompatScriptWriter)):
        with engine.begin() as conn:
            conn.exec_driver_sql("UPDATE settings SET value = ? WHERE key = 'llm_provider'",
                                 (f'"{provider}"',))
        assert isinstance(llm.get_script_writer(engine), cls)
