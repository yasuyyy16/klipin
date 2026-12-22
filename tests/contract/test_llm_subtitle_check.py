"""TC-108: tugas LLM `check_subtitles` (K-108): parser saran, tiga adapter, dan pemilihan penyedia."""

import json

import anthropic
import httpx
import httpx2
import pytest

from klipin import secrets
from klipin.config import get_config
from klipin.providers import llm
from klipin.providers.llm import anthropic_script, gemini, openai_compat, subtitle_check
from klipin.providers.llm.base import (
    SubtitleCheckError,
    SubtitleCheckerUnavailable,
    SubtitleCheckInput,
    WordFix,
)

BASE = "http://localhost:20128/v1"
WORDS = ["punya", "Nikobelik.", "Anjing", "polisi,", "rokok,", "yang", "udah", "WC.", "Bau", "pasting"]
INPUT = SubtitleCheckInput(words=WORDS, language="id", stream_title="GTA 6 tamat", channel_name="Windah",
                           context_before="kata sebelum", context_after="kata sesudah")
FIX = {"first": 1, "last": 1, "text": "Niko Bellic", "reason": "Nama karakter GTA salah tulis."}
GOOD = {"corrections": [FIX]}
EXPECTED = [WordFix(1, 1, "Niko Bellic.", "Nama karakter GTA salah tulis.")]


def _parse(*items: dict) -> list[WordFix] | None:
    return subtitle_check.parse(json.dumps({"corrections": list(items)}), WORDS)[0]


def test_parse_keeps_trailing_punctuation_of_replaced_word():
    assert _parse(FIX) == EXPECTED
    assert _parse({**FIX, "first": 4, "last": 4, "text": "Rocco"})[0].text == "Rocco,"
    assert _parse({**FIX, "text": "Niko Bellic!"})[0].text == "Niko Bellic!"
    assert _parse({**FIX, "first": 9, "last": 9, "text": "pesing"})[0].text == "pesing"


@pytest.mark.parametrize("bad", [
    {"first": -1}, {"last": 10}, {"first": 3, "last": 2}, {"first": 0, "last": 5},
    {"text": "  "}, {"text": "x" * 101}, {"text": "nikobelik"}, {"text": 7}, {"first": "a"},
    {"first": True},
])
def test_parse_drops_unusable_suggestion_and_keeps_the_rest(bad):
    other = {"first": 9, "last": 9, "text": "pesing", "reason": "Bau WC."}
    assert _parse({**FIX, **bad}, other) == [WordFix(9, 9, "pesing", "Bau WC.")]


def test_parse_drops_overlap_and_sorts():
    out = _parse({"first": 8, "last": 9, "text": "Bau pesing", "reason": ""}, FIX,
                 {"first": 9, "last": 9, "text": "pusing", "reason": ""})
    assert [(f.first, f.last) for f in out] == [(1, 1), (8, 9)]


@pytest.mark.parametrize("body", ["bukan json", "[]", "{}", '{"corrections": "x"}'])
def test_parse_rejects_wrong_shape(body):
    fixes, detail = subtitle_check.parse(body, WORDS)
    assert fixes is None and detail


def test_parse_accepts_empty_list():
    assert subtitle_check.parse('{"corrections": []}', WORDS) == ([], "")


def test_prompt_numbers_words_and_carries_context():
    prompt = subtitle_check.build_prompt(INPUT)
    assert "0:punya 1:Nikobelik." in prompt and "9:pasting" in prompt
    for part in ("GTA 6 tamat", "Windah", "kata sebelum", "kata sesudah"):
        assert part in prompt


class Queue:
    """Antrean respons; respons terakhir diulang."""

    def __init__(self, response_cls, *responses: tuple[int, dict]) -> None:
        self.response_cls, self.queue, self.count = response_cls, list(responses), 0

    def __call__(self, request):
        self.count += 1
        status, body = self.queue.pop(0) if len(self.queue) > 1 else self.queue[0]
        return self.response_cls(status, json=body)


def _anthropic(*responses):
    server = Queue(httpx2.Response, *responses)
    client = anthropic.Anthropic(api_key="k", max_retries=0, http_client=anthropic.DefaultHttpxClient(
        transport=httpx2.MockTransport(server)))
    return anthropic_script.AnthropicSubtitleChecker("k", "m", client=client, sleep=lambda _: None), server


def _gemini(*responses):
    server = Queue(httpx.Response, *responses)
    client = httpx.Client(transport=httpx.MockTransport(server))
    return gemini.GeminiSubtitleChecker("k", "m", client=client, sleep=lambda _: None), server


def _openai(*responses):
    server = Queue(httpx.Response, *responses)
    client = httpx.Client(transport=httpx.MockTransport(server))
    return openai_compat.OpenAICompatSubtitleChecker("k", "m", BASE, client=client,
                                                     sleep=lambda _: None), server


ADAPTERS = {
    "anthropic": (_anthropic, {"id": "msg_1", "type": "message", "role": "assistant", "model": "m",
                               "content": [{"type": "text", "text": json.dumps(GOOD)}],
                               "stop_reason": "end_turn", "stop_sequence": None,
                               "usage": {"input_tokens": 1, "output_tokens": 1}}),
    "gemini": (_gemini, {"candidates": [{"content": {"parts": [{"text": json.dumps(GOOD)}]},
                                         "finishReason": "STOP"}]}),
    "openai_compat": (_openai, {"choices": [{"index": 0, "finish_reason": "stop", "message": {
        "role": "assistant", "content": f"```json\n{json.dumps(GOOD)}\n```"}}]}),
}
BUSY = (503, {"type": "error", "error": {"type": "overloaded_error", "message": "penuh"}})
DENIED = (401, {"type": "error", "error": {"type": "authentication_error", "message": "key salah"}})


@pytest.mark.parametrize("name", ADAPTERS)
def test_adapter_retries_busy_provider(name):
    make, ok = ADAPTERS[name]
    checker, server = make(BUSY, (200, ok))
    assert checker.check(INPUT) == EXPECTED
    assert server.count == 2


@pytest.mark.parametrize("name", ADAPTERS)
def test_adapter_reports_provider_error(name):
    checker, server = ADAPTERS[name][0](DENIED)
    with pytest.raises(SubtitleCheckError) as exc:
        checker.check(INPUT)
    assert exc.value.detail.startswith("HTTP 401") and server.count == 1


def _settings(engine, **values):
    with engine.begin() as conn:
        for key, value in values.items():
            conn.exec_driver_sql("UPDATE settings SET value = ? WHERE key = ?", (json.dumps(value), key))


def test_factory_uses_translate_model_of_selected_provider(engine, home, memory_keyring, monkeypatch):
    monkeypatch.setenv("KLIPIN_PROVIDERS", "real")
    get_config.cache_clear()
    with pytest.raises(SubtitleCheckerUnavailable, match="API key"):
        llm.get_subtitle_checker(engine)
    secrets.set_secret("llm_api_key", "sk-uji")
    with pytest.raises(SubtitleCheckerUnavailable, match="Model"):
        llm.get_subtitle_checker(engine)

    _settings(engine, llm_models={"translate_lines": "model-t"}, llm_provider="openai_compat")
    with pytest.raises(SubtitleCheckerUnavailable, match="Base URL"):
        llm.get_subtitle_checker(engine)
    for provider, cls in (("anthropic", anthropic_script.AnthropicSubtitleChecker),
                          ("gemini", gemini.GeminiSubtitleChecker),
                          ("openai_compat", openai_compat.OpenAICompatSubtitleChecker)):
        _settings(engine, llm_provider=provider, llm_base_url=BASE)
        checker = llm.get_subtitle_checker(engine)
        assert isinstance(checker, cls) and checker.model == "model-t"
