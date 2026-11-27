"""Uji kontrak HTTP & factory adapter OpenAI-Compatible (9Router / Proxy / Lokal)."""

import json
import threading
import time

import httpx
import pytest

from klipin import secrets
from klipin.config import get_config
from klipin.providers import connection, llm
from klipin.providers.llm import openai_compat
from klipin.providers.llm.base import (
    CaptionInput,
    CaptionWriterError,
    CaptionWriterUnavailable,
    JudgeUnavailable,
    PlatformLimit,
    TranslateInput,
    TranslateLineInput,
    TranslationError,
    TranslatorUnavailable,
    WindowInput,
)
from klipin.worker.process import JobCancelled

KEY = "sk-451-uji-9router-123456"
BASE = "http://localhost:20128/v1"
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


def _chat_ok(payload: object, *, think: bool = False, fenced: bool = False, finish_reason: str = "stop") -> dict:
    raw = payload if isinstance(payload, str) else json.dumps(payload, ensure_ascii=False)
    if fenced:
        raw = f"```json\n{raw}\n```"
    if think:
        raw = f"<think>analisis dulu</think>\n{raw}"
    return {
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": raw},
                "finish_reason": finish_reason,
            }
        ]
    }


def test_openai_compat_judge_success_and_think_fence():
    payload = {
        "score": 85,
        "category": "hype",
        "reason": "Momen kaget bareng chat",
        "suggested_start_s": 10.0,
        "suggested_end_s": 50.0,
        "title": "Kaget pas boss muncul",
    }
    server = MockServer((200, _chat_ok(payload, think=True, fenced=True)))
    judge = openai_compat.OpenAICompatJudge(
        KEY, "gemini/gemini-2.5-flash", f"{BASE}/", client=_client(server), sleep=lambda _: None
    )
    res = judge.judge(WINDOW)
    assert res.status == "done" and res.attempts == 1
    assert res.judgement is not None and res.judgement.score == 85

    req = server.requests[0]
    assert str(req.url) == f"{BASE}/chat/completions"
    assert req.headers["authorization"] == f"Bearer {KEY}"
    body = server.bodies()[0]
    assert body["model"] == "gemini/gemini-2.5-flash"
    assert body["stream"] is False
    assert body["response_format"] == {"type": "json_object"}
    assert "score" in body["messages"][0]["content"]


def test_openai_compat_reassembles_sse_stream_chunks():
    payload = {
        "score": 88,
        "category": "hype",
        "reason": "Momen lucu",
        "suggested_start_s": 5.0,
        "suggested_end_s": 35.0,
        "title": "Ngakak bareng",
    }
    raw = json.dumps(payload, ensure_ascii=False)
    half = len(raw) // 2
    sse_text = (
        f"data: {json.dumps({'choices': [{'delta': {'content': raw[:half]}, 'finish_reason': None}]})}\n\n"
        f"data: {json.dumps({'choices': [{'delta': {'content': raw[half:]}, 'finish_reason': 'stop'}]})}\n\n"
        "data: [DONE]\n\n"
    )
    client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _req: httpx.Response(200, text=sse_text, headers={"content-type": "text/event-stream"})
        )
    )
    res = openai_compat.OpenAICompatJudge(KEY, "m", BASE, client=client, sleep=lambda _: None).judge(WINDOW)
    assert res.status == "done" and res.judgement is not None
    assert res.judgement.score == 88 and res.judgement.title == "Ngakak bareng"


def test_openai_compat_fallback_without_response_format():
    payload = {
        "score": 78,
        "category": "lucu",
        "reason": "Momen lucu",
        "suggested_start_s": 2.0,
        "suggested_end_s": 30.0,
        "title": "Salah pencet",
    }
    server = MockServer(
        (400, {"error": {"message": "response_format json_object is not supported"}}),
        (200, _chat_ok(payload)),
    )
    judge = openai_compat.OpenAICompatJudge(
        KEY, "combo-gratis", BASE, client=_client(server), sleep=lambda _: None
    )
    res = judge.judge(WINDOW)
    assert res.status == "done"
    assert len(server.requests) == 2
    assert "response_format" in server.bodies()[0]
    assert "response_format" not in server.bodies()[1]


def test_openai_compat_judge_retries_refusal_429_and_unavailable():
    valid = {
        "score": 81,
        "category": "hype",
        "reason": "Bagus",
        "suggested_start_s": 5.0,
        "suggested_end_s": 40.0,
        "title": "Klip bagus",
    }
    len_body = _chat_ok(valid, finish_reason="length")
    srv_len = MockServer((200, len_body), (200, _chat_ok(valid)))
    res = openai_compat.OpenAICompatJudge(
        KEY, "m", BASE, client=_client(srv_len), sleep=lambda _: None
    ).judge(WINDOW)
    assert (res.status, res.attempts) == ("done", 2)

    srv_bad = MockServer((200, _chat_ok({"score": 200})), (200, _chat_ok({"score": 200})))
    res_bad = openai_compat.OpenAICompatJudge(
        KEY, "m", BASE, client=_client(srv_bad), sleep=lambda _: None
    ).judge(WINDOW)
    assert (res_bad.status, res_bad.attempts) == ("invalid", 2)

    srv_ref = MockServer((200, {"choices": [{"message": {"refusal": "policy"}, "finish_reason": "content_filter"}]}))
    res_ref = openai_compat.OpenAICompatJudge(
        KEY, "m", BASE, client=_client(srv_ref), sleep=lambda _: None
    ).judge(WINDOW)
    assert res_ref.status == "failed" and len(srv_ref.requests) == 1

    sleeps: list[float] = []
    srv_429 = MockServer((429, {"error": {"message": "rate limit"}}, {"Retry-After": "9"}), (200, _chat_ok(valid)))
    res_429 = openai_compat.OpenAICompatJudge(
        KEY, "m", BASE, client=_client(srv_429), sleep=sleeps.append
    ).judge(WINDOW)
    assert res_429.status == "done" and sleeps == [9.0]

    for status in (401, 403, 404):
        err_srv = MockServer((status, {"error": {"message": "bad"}}))
        with pytest.raises(JudgeUnavailable):
            openai_compat.OpenAICompatJudge(
                KEY, "m", BASE, client=_client(err_srv), sleep=lambda _: None
            ).judge(WINDOW)

    with pytest.raises(JudgeUnavailable):
        openai_compat.OpenAICompatJudge(
            KEY, "m", "ftp://bad-url", client=_client(srv_ref), sleep=lambda _: None
        ).judge(WINDOW)


def test_openai_compat_judge_cancel():
    srv = MockServer((200, _chat_ok({"score": 50})))
    judge = openai_compat.OpenAICompatJudge(KEY, "m", BASE, client=_client(srv), sleep=lambda _: None)
    with pytest.raises(JobCancelled):
        judge.judge(WINDOW, should_cancel=lambda: True)
    assert srv.requests == []


def test_openai_compat_translator_contract():
    tr_empty = openai_compat.OpenAICompatTranslator(
        KEY, "m", BASE, client=_client(MockServer()), sleep=lambda _: None
    )
    assert tr_empty.translate(TranslateInput(lines=[])) == []

    inp = TranslateInput(
        lines=[TranslateLineInput(i=0, text="Look out!"), TranslateLineInput(i=1, text="Run")]
    )
    good = {"lines": [{"i": 0, "text": "Awas!"}, {"i": 1, "text": "Lari"}]}
    srv = MockServer(
        (400, {"error": {"message": "json_object unsupported"}}),
        (200, _chat_ok(good, think=True, fenced=True)),
    )
    out = openai_compat.OpenAICompatTranslator(
        KEY, "m", BASE, client=_client(srv), sleep=lambda _: None
    ).translate(inp)
    assert out == ["Awas!", "Lari"]
    assert "response_format" not in srv.bodies()[1]

    srv_bad_then_ok = MockServer((200, _chat_ok({"lines": [{"i": 0, "text": "Awas!"}]})), (200, _chat_ok(good)))
    assert openai_compat.OpenAICompatTranslator(
        KEY, "m", BASE, client=_client(srv_bad_then_ok), sleep=lambda _: None
    ).translate(inp) == ["Awas!", "Lari"]

    sleeps: list[float] = []
    srv_429 = MockServer((429, {"error": {"message": "busy"}}), (200, _chat_ok(good)))
    assert openai_compat.OpenAICompatTranslator(
        KEY, "m", BASE, client=_client(srv_429), sleep=sleeps.append
    ).translate(inp) == ["Awas!", "Lari"]
    assert len(sleeps) == 1

    with pytest.raises(TranslationError):
        openai_compat.OpenAICompatTranslator(
            KEY, "m", BASE, client=_client(MockServer((401, {"error": {"message": "auth"}}))), sleep=lambda _: None
        ).translate(inp)


def test_openai_compat_caption_writer_contract():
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
    valid = {
        "youtube": {
            "title": "<Kaget> Boss muncul",
            "caption": "Klip pas boss muncul.",
            "hashtags": ["gaming", "horor", "shorts"],
        },
        "tiktok": {
            "caption": "Hampir copot!",
            "hashtags": ["fyp", "gaming", "live"],
        },
    }
    srv = MockServer((200, _chat_ok({"youtube": {"caption": "kurang"}})), (200, _chat_ok(valid)))
    drafts = openai_compat.OpenAICompatCaptionWriter(
        KEY, "m", BASE, client=_client(srv), sleep=lambda _: None
    ).write(inp)
    assert drafts["youtube"].title == "Kaget Boss muncul"
    assert drafts["youtube"].hashtags == ["#gaming", "#horor", "#shorts"]

    sleeps: list[float] = []
    srv_429 = MockServer((429, {}), (200, _chat_ok(valid)))
    assert set(
        openai_compat.OpenAICompatCaptionWriter(
            KEY, "m", BASE, client=_client(srv_429), sleep=sleeps.append
        ).write(inp)
    ) == {"youtube", "tiktok"}
    assert len(sleeps) == 1

    with pytest.raises(CaptionWriterError):
        openai_compat.OpenAICompatCaptionWriter(
            KEY, "m", BASE, client=_client(MockServer((401, {}))), sleep=lambda _: None
        ).write(inp)


def test_openai_compat_test_key_and_errors():
    ok_srv = MockServer((200, {"data": [{"id": "combo-1"}]}))
    openai_compat.test_key(KEY, f"{BASE}/", client=_client(ok_srv))
    assert str(ok_srv.requests[0].url) == f"{BASE}/models"
    assert ok_srv.requests[0].headers["authorization"] == f"Bearer {KEY}"

    with pytest.raises(openai_compat.OpenAICompatAuthError):
        openai_compat.test_key(KEY, BASE, client=_client(MockServer((401, {"error": {"message": "bad key"}}))))

    with pytest.raises(openai_compat.OpenAICompatApiError):
        openai_compat.test_key(KEY, None)

    def _connect_error(_request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused")

    conn_client = httpx.Client(transport=httpx.MockTransport(_connect_error))
    with pytest.raises(openai_compat.OpenAICompatApiError, match="Tidak dapat terhubung"):
        openai_compat.test_key(KEY, BASE, client=conn_client)


def test_factory_endpoint_and_concurrency_openai_compat(engine, home, memory_keyring, monkeypatch, api):
    monkeypatch.setenv("KLIPIN_PROVIDERS", "real")
    get_config.cache_clear()
    secrets.set_secret("llm_api_key", KEY)

    with engine.begin() as conn:
        conn.exec_driver_sql("""UPDATE settings SET value = '"openai_compat"' WHERE key = 'llm_provider'""")
        conn.exec_driver_sql(
            """UPDATE settings SET value = '{"judge_highlight": "combo-1",
               "translate_lines": "combo-2", "write_captions": "combo-3"}' WHERE key = 'llm_models'"""
        )

    # Tanpa llm_base_url harus menolak dengan Unavailable
    with pytest.raises(JudgeUnavailable):
        llm.get_judge(engine)
    with pytest.raises(TranslatorUnavailable):
        llm.get_translator(engine)
    with pytest.raises(CaptionWriterUnavailable):
        llm.get_caption_writer(engine)

    with engine.begin() as conn:
        conn.exec_driver_sql(
            """UPDATE settings SET value = '"http://localhost:20128/v1"' WHERE key = 'llm_base_url'"""
        )

    judge = llm.get_judge(engine)
    translator = llm.get_translator(engine)
    writer = llm.get_caption_writer(engine)
    assert isinstance(judge, openai_compat.OpenAICompatJudge) and judge.base_url == BASE
    assert isinstance(translator, openai_compat.OpenAICompatTranslator) and translator.base_url == BASE
    assert isinstance(writer, openai_compat.OpenAICompatCaptionWriter) and writer.base_url == BASE

    active, peak, lock = 0, 0, threading.Lock()

    class SlowCompat(openai_compat.OpenAICompatJudge):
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
    results = llm.judge_all(SlowCompat(KEY, "combo-1", BASE), windows)
    assert len(results) == 6 and peak == 2

    calls: list[tuple[str, str | None]] = []
    with monkeypatch.context() as mp:
        mp.setattr(openai_compat, "test_key", lambda v, b: calls.append((v, b)))
        body = api.post("/api/v1/secrets/llm_api_key/test").json()
    assert body["ok"] is True and body["provider"] == "openai_compat" and calls == [(KEY, BASE)]

    res_bad = connection.test_connection("openai_compat", KEY, base_url=None)
    assert res_bad["ok"] is False and "Base URL" in res_bad["error"]
