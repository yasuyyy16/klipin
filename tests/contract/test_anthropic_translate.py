"""T-044: Translator EN->ID - adapter Anthropic (kontrak HTTP via MockTransport), FakeTranslator,
dan pemilihan penyedia. Tanpa panggilan API berbayar."""

import json
from pathlib import Path

import anthropic
import httpx2
import pytest

from klipin import secrets
from klipin.config import get_config
from klipin.providers import llm
from klipin.providers.llm import anthropic_translate as at
from klipin.providers.llm.base import (
    MSG_TRANSLATE_FAILED,
    MSG_TRANSLATE_NO_KEY,
    MSG_TRANSLATE_NO_MODEL,
    TranslateInput,
    TranslateLineInput,
    TranslationError,
    TranslatorUnavailable,
)

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "providers"
KEY = "sk-uji-anthropic-123"
INPUT = TranslateInput(
    lines=[
        TranslateLineInput(i=0, text="Dude he actually jumped!"),
        TranslateLineInput(i=1, text="Let us keep playing!"),
    ],
    source_language="en",
    context_before=["Earlier segment line"],
    context_after=["Following segment line"],
)


def fixture(name: str) -> dict:
    return json.loads((FIXTURES / f"anthropic_{name}.json").read_text(encoding="utf-8"))


class Server:
    """Antrean respons palsu untuk POST /v1/messages."""

    def __init__(self, *responses: tuple[int, dict]) -> None:
        self.queue = list(responses)
        self.requests: list[httpx2.Request] = []

    def __call__(self, request: httpx2.Request) -> httpx2.Response:
        self.requests.append(request)
        status, body = self.queue.pop(0) if len(self.queue) > 1 else self.queue[0]
        return httpx2.Response(status, json=body)

    def bodies(self) -> list[dict]:
        return [json.loads(r.content) for r in self.requests]


def translator_for(server: Server, sleeps: list | None = None) -> at.AnthropicTranslator:
    client = anthropic.Anthropic(
        api_key=KEY,
        max_retries=0,
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(server)),
    )
    return at.AnthropicTranslator(
        KEY,
        "model-uji",
        client=client,
        sleep=(sleeps.append if sleeps is not None else lambda s: None),
    )


def test_success_request_shape_and_ordered_result():
    # Item dibalik urutannya di respons → hasil tetap mengikuti indeks 0, 1.
    swapped = fixture("translate_success")
    swapped["content"] = [{
        "type": "text",
        "text": json.dumps({
            "lines": [
                {"i": 1, "text": "Ayo lanjut main lagi!"},
                {"i": 0, "text": "Gila, dia beneran lompat!"},
            ]
        }),
    }]
    server = Server((200, swapped))
    out = translator_for(server).translate(INPUT)
    assert out == ["Gila, dia beneran lompat!", "Ayo lanjut main lagi!"]

    req = server.requests[0]
    assert req.url.path == "/v1/messages"
    body = server.bodies()[0]
    assert body["model"] == "model-uji"
    assert body["max_tokens"] == 1024
    schema = body["output_config"]["format"]["schema"]
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert schema["required"] == ["lines"]
    user = body["messages"][0]["content"]
    assert "Earlier segment line" in user
    assert "Following segment line" in user
    assert "Dude he actually jumped!" in user


def test_invalid_twice_raises_translation_error():
    server = Server((200, fixture("translate_invalid")), (200, fixture("translate_invalid")))
    with pytest.raises(TranslationError) as exc:
        translator_for(server).translate(INPUT)
    assert str(exc.value) == MSG_TRANSLATE_FAILED
    assert len(server.requests) == 2


def test_invalid_once_then_success():
    server = Server((200, fixture("translate_invalid")), (200, fixture("translate_success")))
    out = translator_for(server).translate(INPUT)
    assert out == ["Gila, dia beneran lompat!", "Ayo lanjut main lagi!"]
    assert len(server.requests) == 2


@pytest.mark.parametrize("patch", [
    {"content": [{"type": "text", "text": json.dumps({"lines": [{"i": 0, "text": "Hanya satu"}]})}]},
    {"content": [{"type": "text", "text": json.dumps({"lines": [{"i": 0, "text": "A"}, {"i": 2, "text": "B"}]})}]},
    {"content": [{"type": "text", "text": json.dumps({"lines": [{"i": 0, "text": "   "}, {"i": 1, "text": "B"}]})}]},
    {"stop_reason": "max_tokens"},
])
def test_bad_shape_or_truncated_retried_and_rejected(patch):
    bad = {**fixture("translate_success"), **patch}
    server = Server((200, bad), (200, bad))
    with pytest.raises(TranslationError):
        translator_for(server).translate(INPUT)
    assert len(server.requests) == 2


def test_transient_429_retried_then_success():
    sleeps: list[float] = []
    server = Server((429, fixture("429")), (200, fixture("translate_success")))
    out = translator_for(server, sleeps).translate(INPUT)
    assert out == ["Gila, dia beneran lompat!", "Ayo lanjut main lagi!"]
    assert len(server.requests) == 2 and len(sleeps) == 1
    assert 1.0 <= sleeps[0] <= 1.25


def test_transient_529_twice_raises_translation_error():
    sleeps: list[float] = []
    server = Server((529, fixture("529")), (529, fixture("529")))
    with pytest.raises(TranslationError) as exc:
        translator_for(server, sleeps).translate(INPUT)
    assert str(exc.value) == MSG_TRANSLATE_FAILED
    assert len(server.requests) == 2 and len(sleeps) == 1


@pytest.mark.parametrize(("status", "name"), [(401, "401"), (404, "404")])
def test_auth_or_model_error_fails_fast_without_leaking_key(status, name):
    server = Server((status, fixture(name)))
    with pytest.raises(TranslationError) as exc:
        translator_for(server).translate(INPUT)
    assert str(exc.value) == MSG_TRANSLATE_FAILED
    assert KEY not in exc.value.detail
    assert len(server.requests) == 1


def test_empty_input_returns_empty_without_request():
    server = Server((200, fixture("translate_success")))
    assert translator_for(server).translate(TranslateInput(lines=[])) == []
    assert server.requests == []


def test_get_translator_selection(engine, home, memory_keyring, monkeypatch):
    with pytest.raises(TranslatorUnavailable) as exc:
        llm.get_translator(engine)
    assert str(exc.value) == MSG_TRANSLATE_NO_KEY

    secrets.set_secret("llm_api_key", KEY)
    assert isinstance(llm.get_translator(engine), llm.FakeTranslator)

    monkeypatch.setenv("KLIPIN_PROVIDERS", "real")
    get_config.cache_clear()
    with pytest.raises(TranslatorUnavailable) as exc:
        llm.get_translator(engine)
    assert str(exc.value) == MSG_TRANSLATE_NO_MODEL

    with engine.begin() as conn:
        conn.exec_driver_sql(
            """UPDATE settings SET value = '{"judge_highlight": null,
            "translate_lines": "model-uji", "write_captions": null}' WHERE key = 'llm_models'"""
        )
    tr = llm.get_translator(engine)
    assert isinstance(tr, at.AnthropicTranslator) and tr.model == "model-uji"
