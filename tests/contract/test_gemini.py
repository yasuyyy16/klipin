"""Uji kontrak HTTP & factory adapter Google Gemini API (`v1beta`), tanpa panggilan jaringan."""

import json
import threading
import time

import httpx
import pytest

from klipin import secrets
from klipin.config import get_config
from klipin.providers import connection, llm
from klipin.providers.llm import gemini
from klipin.providers.llm.base import (
    CaptionInput,
    CaptionWriterError,
    JudgeUnavailable,
    PlatformLimit,
    TranslateInput,
    TranslateLineInput,
    TranslationError,
    WindowInput,
)
from klipin.worker.process import JobCancelled

KEY = "AIzaSyUjiContohGeminiKey1234567890"
WINDOW = WindowInput(
    key=7,
    start_ms=600_000,
    end_ms=660_000,
    language="en",
    transcript=["[3.0] S1: what was that", "[5.5] S2: bro I jumped"],
    audio_signal=0.91,
    chat_signal=0.84,
    layout_preset="gaming",
)


class MockServer:
    """Antrean respons mock untuk `httpx.MockTransport`."""

    def __init__(self, *responses: tuple[int, dict, dict[str, str]] | tuple[int, dict]) -> None:
        self.queue = [
            (r[0], r[1], r[2] if len(r) > 2 else {})
            for r in responses
        ]
        self.requests: list[httpx.Request] = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        status, body, headers = self.queue.pop(0) if len(self.queue) > 1 else self.queue[0]
        return httpx.Response(status, json=body, headers=headers)

    def bodies(self) -> list[dict]:
        return [json.loads(r.content) for r in self.requests]


def _client(server: MockServer) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(server))


def _ok_body(payload: object, *, thought: bool = False, fenced: bool = False) -> dict:
    raw = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    if fenced:
        raw = f"```json\n{raw}\n```"
    parts: list[dict] = []
    if thought:
        parts.append({"thought": True, "text": "berpikir internal dulu"})
    parts.append({"text": raw})
    return {"candidates": [{"content": {"role": "model", "parts": parts}, "finishReason": "STOP"}]}


def test_gemini_judge_success_request_shape_and_thought_skip():
    payload = {
        "score": 88,
        "category": "hype",
        "reason": "Reaksi kaget serentak bersama chat",
        "suggested_start_s": 10.5,
        "suggested_end_s": 52.0,
        "title": "Kaget bareng saat boss muncul",
    }
    server = MockServer((200, _ok_body(payload, thought=True)))
    judge = gemini.GeminiJudge(KEY, "model-uji", client=_client(server), sleep=lambda _: None)

    result = judge.judge(WINDOW)
    assert result.status == "done" and result.attempts == 1
    assert result.judgement is not None
    assert (result.judgement.score, result.judgement.category) == (88, "hype")

    req = server.requests[0]
    assert req.url.path == "/v1beta/models/model-uji:generateContent"
    assert "key=" not in str(req.url)
    assert req.headers["x-goog-api-key"] == KEY

    body = server.bodies()[0]
    assert body["system_instruction"]["parts"][0]["text"]
    gen_cfg = body["generationConfig"]
    assert gen_cfg["responseMimeType"] == "application/json"
    schema = gen_cfg["responseSchema"]
    assert schema["type"] == "OBJECT"
    assert "additionalProperties" not in schema
    assert schema["properties"]["score"]["type"] == "INTEGER"
    assert set(schema["required"]) == {
        "score",
        "category",
        "reason",
        "suggested_start_s",
        "suggested_end_s",
        "title",
    }


def test_gemini_judge_normalizes_models_prefix_and_rejects_bad_model():
    payload = {
        "score": 72,
        "category": "lucu",
        "reason": "Momen lucu saat salah pencet",
        "suggested_start_s": 5.0,
        "suggested_end_s": 35.0,
        "title": "Salah pencet pas momen penting",
    }
    server = MockServer((200, _ok_body(payload)))
    judge = gemini.GeminiJudge(KEY, "models/model-uji", client=_client(server), sleep=lambda _: None)
    assert judge.judge(WINDOW).status == "done"
    assert server.requests[0].url.path == "/v1beta/models/model-uji:generateContent"

    bad = gemini.GeminiJudge(KEY, "bad/model/name", client=_client(server), sleep=lambda _: None)
    with pytest.raises(JudgeUnavailable):
        bad.judge(WINDOW)


def test_gemini_judge_validation_retries_and_max_tokens():
    invalid_payload = {"score": 150, "category": "hype"}
    valid_payload = {
        "score": 80,
        "category": "hype",
        "reason": "Bagus dan lucu",
        "suggested_start_s": 2.0,
        "suggested_end_s": 30.0,
        "title": "Klip seru",
    }
    server = MockServer((200, _ok_body(invalid_payload)), (200, _ok_body(invalid_payload)))
    res = gemini.GeminiJudge(KEY, "m", client=_client(server), sleep=lambda _: None).judge(WINDOW)
    assert (res.status, res.judgement, res.attempts) == ("invalid", None, 2)
    assert len(server.requests) == 2

    max_tok_body = {
        "candidates": [
            {"content": {"parts": [{"text": json.dumps(valid_payload)}]}, "finishReason": "MAX_TOKENS"}
        ]
    }
    server2 = MockServer((200, max_tok_body), (200, _ok_body(valid_payload)))
    res2 = gemini.GeminiJudge(KEY, "m", client=_client(server2), sleep=lambda _: None).judge(WINDOW)
    assert (res2.status, res2.attempts) == ("done", 2)


@pytest.mark.parametrize(
    "body",
    [
        {"candidates": [{"finishReason": "SAFETY"}]},
        {"promptFeedback": {"blockReason": "SAFETY"}},
    ],
)
def test_gemini_judge_safety_and_block_no_retry(body):
    server = MockServer((200, body))
    res = gemini.GeminiJudge(KEY, "m", client=_client(server), sleep=lambda _: None).judge(WINDOW)
    assert res.status == "failed"
    assert len(server.requests) == 1


def test_gemini_judge_rate_limit_retry_after_and_unavailable():
    sleeps: list[float] = []
    valid_payload = {
        "score": 76,
        "category": "informatif",
        "reason": "Penjelasan cepat",
        "suggested_start_s": 1.0,
        "suggested_end_s": 25.0,
        "title": "Tips cepat",
    }
    server = MockServer(
        (429, {"error": {"code": 429, "message": "Quota exceeded"}}, {"Retry-After": "12"}),
        (200, _ok_body(valid_payload)),
    )
    res = gemini.GeminiJudge(KEY, "m", client=_client(server), sleep=sleeps.append).judge(WINDOW)
    assert res.status == "done" and len(server.requests) == 2
    assert sleeps == [12.0]

    for status in (400, 401, 403, 404):
        err_server = MockServer(
            (status, {"error": {"code": status, "message": "Invalid", "status": "INVALID_ARGUMENT"}})
        )
        with pytest.raises(JudgeUnavailable) as exc:
            gemini.GeminiJudge(KEY, "m", client=_client(err_server), sleep=lambda _: None).judge(WINDOW)
        assert KEY not in exc.value.detail


def test_gemini_judge_cancel():
    server = MockServer((200, _ok_body({"score": 50})))
    judge = gemini.GeminiJudge(KEY, "m", client=_client(server), sleep=lambda _: None)
    with pytest.raises(JobCancelled):
        judge.judge(WINDOW, should_cancel=lambda: True)
    assert server.requests == []


def test_gemini_translator_contract():
    tr = gemini.GeminiTranslator(KEY, "m", client=_client(MockServer()), sleep=lambda _: None)
    assert tr.translate(TranslateInput(lines=[])) == []

    inp = TranslateInput(
        lines=[TranslateLineInput(i=0, text="Dude look!"), TranslateLineInput(i=1, text="Run now")],
        context_before=["Earlier line"],
        context_after=["Later line"],
    )
    bad_idx = {"lines": [{"i": 0, "text": "Bro lihat!"}]}
    good = {"lines": [{"i": 0, "text": "Bro lihat!"}, {"i": 1, "text": "Lari sekarang"}]}

    server = MockServer(
        (200, _ok_body(bad_idx)),
        (200, _ok_body(good, thought=True, fenced=True)),
    )
    out = gemini.GeminiTranslator(KEY, "m", client=_client(server), sleep=lambda _: None).translate(inp)
    assert out == ["Bro lihat!", "Lari sekarang"]
    assert server.requests[0].headers["x-goog-api-key"] == KEY
    assert "key=" not in str(server.requests[0].url)

    sleeps: list[float] = []
    server_429 = MockServer((429, {"error": {"code": 429}}), (200, _ok_body(good)))
    out_429 = gemini.GeminiTranslator(KEY, "m", client=_client(server_429), sleep=sleeps.append).translate(inp)
    assert out_429 == ["Bro lihat!", "Lari sekarang"] and len(sleeps) == 1

    for status in (400, 403):
        err_srv = MockServer((status, {"error": {"code": status, "message": "Bad key"}}))
        with pytest.raises(TranslationError):
            gemini.GeminiTranslator(KEY, "m", client=_client(err_srv), sleep=lambda _: None).translate(inp)


def test_gemini_caption_writer_contract():
    inp = CaptionInput(
        transcript="Bro itu gila banget sih",
        title="Boss muncul",
        channel_name="KanalUji",
        category="hype",
        language="id",
        platforms=[
            PlatformLimit(platform="youtube", caption_max=5000, title_max=100),
            PlatformLimit(platform="tiktok", caption_max=2200),
        ],
    )
    invalid = {"youtube": {"caption": "kurang tiktok"}}
    valid = {
        "youtube": {
            "title": "<Kaget> Boss muncul tiba-tiba",
            "caption": "Klip pas boss muncul dadakan.",
            "hashtags": ["gaming", "#Horor", "#horor", "Shorts"],
        },
        "tiktok": {
            "caption": "Jantung hampir copot bro!",
            "hashtags": ["fyp", "gaming", "livestream"],
        },
    }
    server = MockServer((200, _ok_body(invalid)), (200, _ok_body(valid)))
    drafts = gemini.GeminiCaptionWriter(KEY, "m", client=_client(server), sleep=lambda _: None).write(inp)
    assert drafts["youtube"].title == "Kaget Boss muncul tiba-tiba"
    assert drafts["youtube"].hashtags == ["#gaming", "#Horor", "#Shorts"]
    assert drafts["tiktok"].hashtags == ["#fyp", "#gaming", "#livestream"]

    schema = server.bodies()[0]["generationConfig"]["responseSchema"]
    assert schema["type"] == "OBJECT"
    assert "additionalProperties" not in schema
    assert set(schema["required"]) == {"youtube", "tiktok"}
    assert "additionalProperties" not in schema["properties"]["youtube"]

    sleeps: list[float] = []
    srv_429 = MockServer((429, {"error": {"code": 429}}), (200, _ok_body(valid)))
    assert set(
        gemini.GeminiCaptionWriter(KEY, "m", client=_client(srv_429), sleep=sleeps.append).write(inp)
    ) == {"youtube", "tiktok"}
    assert len(sleeps) == 1

    for status in (400, 403):
        err_srv = MockServer((status, {"error": {"code": status, "message": "Forbidden"}}))
        with pytest.raises(CaptionWriterError):
            gemini.GeminiCaptionWriter(KEY, "m", client=_client(err_srv), sleep=lambda _: None).write(inp)


def test_gemini_test_key_and_connection():
    ok_srv = MockServer((200, {"models": []}))
    gemini.test_key(KEY, client=_client(ok_srv))
    req = ok_srv.requests[0]
    assert req.url.path == "/v1beta/models"
    assert dict(req.url.params) == {"pageSize": "1"}
    assert req.headers["x-goog-api-key"] == KEY
    assert "key=" not in str(req.url)

    bad_key_body = {
        "error": {
            "code": 400,
            "message": "API key not valid. Please pass a valid API key.",
            "status": "INVALID_ARGUMENT",
            "details": [{"reason": "API_KEY_INVALID"}],
        }
    }
    with pytest.raises(gemini.GeminiAuthError):
        gemini.test_key(KEY, client=_client(MockServer((400, bad_key_body))))
    with pytest.raises(gemini.GeminiAuthError):
        gemini.test_key(KEY, client=_client(MockServer((403, {"error": {"code": 403}}))))
    with pytest.raises(gemini.GeminiApiError) as exc:
        gemini.test_key(KEY, client=_client(MockServer((500, {"error": {"code": 500}}))))
    assert not isinstance(exc.value, gemini.GeminiAuthError)


def test_factory_and_concurrency_for_gemini(engine, home, memory_keyring, monkeypatch, api):
    monkeypatch.setenv("KLIPIN_PROVIDERS", "real")
    get_config.cache_clear()
    secrets.set_secret("llm_api_key", KEY)

    with engine.begin() as conn:
        conn.exec_driver_sql("""UPDATE settings SET value = '"gemini"' WHERE key = 'llm_provider'""")
        conn.exec_driver_sql(
            """UPDATE settings SET value = '{"judge_highlight": "model-j",
               "translate_lines": "model-t", "write_captions": "model-c"}' WHERE key = 'llm_models'"""
        )

    judge = llm.get_judge(engine)
    translator = llm.get_translator(engine)
    writer = llm.get_caption_writer(engine)
    assert isinstance(judge, gemini.GeminiJudge) and judge.model == "model-j"
    assert isinstance(translator, gemini.GeminiTranslator) and translator.model == "model-t"
    assert isinstance(writer, gemini.GeminiCaptionWriter) and writer.model == "model-c"

    active, peak, lock = 0, 0, threading.Lock()

    class SlowGemini(gemini.GeminiJudge):
        def judge(self, window, *, should_cancel=None):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(peak, active)
            time.sleep(0.04)
            with lock:
                active -= 1
            return llm.FakeJudge().judge(window)

    windows = [WindowInput(i, i * 30_000, i * 30_000 + 60_000, "id", [], 0.5, None) for i in range(6)]
    results = llm.judge_all(SlowGemini(KEY, "model-j"), windows)
    assert len(results) == 6 and peak == 2

    calls: list[str] = []
    monkeypatch.setattr(gemini, "test_key", lambda value: calls.append(value))
    body = api.post("/api/v1/secrets/llm_api_key/test").json()
    assert body["ok"] is True and body["provider"] == "gemini" and calls == [KEY]

    def fail_auth(_val: str) -> None:
        raise gemini.GeminiAuthError("bad key")

    monkeypatch.setattr(gemini, "test_key", fail_auth)
    res_err = connection.test_connection("gemini", KEY)
    assert res_err["ok"] is False and "ditolak" in res_err["error"]
