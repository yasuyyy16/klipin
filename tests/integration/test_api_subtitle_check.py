"""TC-108: `POST /clips/{id}/check-subtitles` (FR-016, K-108)."""

import json

import pytest
from sqlalchemy import text

from klipin import secrets
from klipin.providers.llm import FakeSubtitleChecker, SubtitleChecker, WordFix
from klipin.subtitles import check as check_mod

URL = "/api/v1/clips/10/check-subtitles"


def add_words(engine, words, *, segment=1, first_id=100, start_ms=10_000, step=500):
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO transcript_segments (id, source_stream_id, chunk_id, start_ms, end_ms, "
                          "speaker, text) VALUES (:i, 1, 1, :a, :b, 'S1', :t)"),
                     {"i": segment, "a": start_ms, "b": start_ms + step * len(words), "t": " ".join(words)})
        conn.execute(text("INSERT INTO transcript_words (id, source_stream_id, segment_id, start_ms, end_ms, word) "
                          "VALUES (:i, 1, :s, :a, :b, :w)"),
                     [{"i": first_id + k, "s": segment, "a": start_ms + k * step, "b": start_ms + k * step + 400,
                       "w": w} for k, w in enumerate(words)])


@pytest.fixture
def db(engine):
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO channels (id, platform, external_id, name) "
                          "VALUES (4, 'youtube', 'UC1', 'Windah')"))
        conn.execute(text("INSERT INTO source_streams (id, channel_id, source_type, platform, source_url, title, "
                          "status, duration_ms, detected_language) VALUES (1, 4, 'vod_url', 'youtube', "
                          "'https://youtu.be/x', 'GTA 6 tamat', 'ready', 900000, 'id')"))
        conn.execute(text("INSERT INTO clips (id, source_stream_id, origin, status, start_ms, end_ms, "
                          "layout_preset_id, subtitle_style_id, title) "
                          "VALUES (10, 1, 'auto', 'candidate', 10000, 310000, 1, 1, 'Judul')"))
        conn.execute(text("INSERT INTO transcription_chunks (id, source_stream_id, chunk_index, start_ms, "
                          "end_ms, status) VALUES (1, 1, 0, 0, 900000, 'done')"))
    secrets.set_secret("llm_api_key", "sk-uji")
    return engine


class Checker(SubtitleChecker):
    """Membalas saran tetap untuk tiap kelompok kata dan mencatat masukannya."""

    name = "uji"

    def __init__(self, *fixes: WordFix) -> None:
        self.fixes, self.calls = list(fixes), []

    def check(self, inp):
        self.calls.append(inp)
        return [f for f in self.fixes if f.last < len(inp.words)]


def use(monkeypatch, checker):
    monkeypatch.setattr(check_mod, "get_subtitle_checker", lambda engine: checker)
    return checker


def test_tc108_returns_suggestions_without_touching_clip(api, db, monkeypatch):
    add_words(db, ["punya", "Nikobelik.", "Anjing", "polisi"])
    checker = use(monkeypatch, Checker(WordFix(3, 3, "Rocco", "Nama anjing.")))
    before = api.get("/api/v1/clips/10").json()

    r = api.post(URL)
    assert r.status_code == 200
    assert r.json() == {"checked_words": 4, "suggestions": [
        {"words": [{"word_id": 103, "original": "polisi", "text": "Rocco"}], "reason": "Nama anjing."}]}
    assert api.get("/api/v1/clips/10").json() == before

    [sent] = checker.calls
    assert sent.words == ["punya", "Nikobelik.", "Anjing", "polisi"]
    assert (sent.stream_title, sent.channel_name, sent.language) == ("GTA 6 tamat", "Windah", "id")


def test_suggestion_with_different_word_count_is_spread_over_words(api, db, monkeypatch):
    add_words(db, ["Nikobelik", "di", "silau", "bin", "itu", "lah"])
    use(monkeypatch, Checker(WordFix(0, 0, "Niko Bellic", ""), WordFix(2, 3, "ubin", ""),
                             WordFix(4, 5, "satu dua tiga", "")))
    words = [s["words"] for s in api.post(URL).json()["suggestions"]]
    assert [[w["text"] for w in s] for s in words] == [["Niko Bellic"], ["ubin", ""], ["satu", "dua tiga"]]


def test_checker_sees_edited_words_and_skips_hidden_ones(api, db, monkeypatch):
    add_words(db, ["halo", "Pomi", "eh", "apa", "kabar"])
    overrides = {"words": {"101": "Tommy", "102": ""}, "line_breaks_after_word_ids": []}
    assert api.patch("/api/v1/clips/10", json={"subtitle_overrides": overrides}).status_code == 200
    checker = use(monkeypatch, Checker(WordFix(2, 2, "siapa", "")))
    body = api.post(URL).json()
    assert checker.calls[0].words == ["halo", "Tommy", "apa", "kabar"]
    assert body["suggestions"][0]["words"] == [{"word_id": 103, "original": "apa", "text": "siapa"}]


def test_long_clip_is_checked_in_batches_with_context(api, db, monkeypatch):
    add_words(db, [f"k{i}" for i in range(450)])
    checker = use(monkeypatch, Checker(WordFix(1, 1, "ganti", "")))
    body = api.post(URL).json()
    assert body["checked_words"] == 450
    assert [s["words"][0]["word_id"] for s in body["suggestions"]] == [101, 301, 501]
    calls = sorted(checker.calls, key=lambda c: int(c.words[0][1:]))
    assert [len(c.words) for c in calls] == [200, 200, 50]
    assert calls[1].context_before.split()[-1] == "k199" and calls[1].context_after.split()[0] == "k400"
    assert calls[0].context_before == "" and calls[2].context_after == ""


def test_speech_around_the_clip_is_sent_as_context(api, db, monkeypatch):
    add_words(db, ["jauh"], segment=1, first_id=1, start_ms=100)
    add_words(db, ["Niko", "Bellic"], segment=2, first_id=50, start_ms=8_000)
    add_words(db, ["halo", "Belik"], segment=3, first_id=100, start_ms=10_000)
    add_words(db, ["lanjut"], segment=4, first_id=200, start_ms=311_000)
    add_words(db, ["terlalu", "jauh"], segment=5, first_id=300, start_ms=500_000)
    with db.begin() as conn:
        conn.execute(text("UPDATE transcript_words SET start_ms = start_ms + 200000, end_ms = end_ms + 200000 "
                          "WHERE id >= 50 AND id < 200"))
        conn.execute(text("UPDATE clips SET start_ms = 210000 WHERE id = 10"))
    checker = use(monkeypatch, Checker())
    assert api.post(URL).json()["checked_words"] == 2
    [sent] = checker.calls
    assert (sent.context_before, sent.words, sent.context_after) == ("Niko Bellic", ["halo", "Belik"], "lanjut")


def test_clip_without_words_makes_no_llm_call(api, db, monkeypatch):
    checker = use(monkeypatch, Checker())
    assert api.post(URL).json() == {"checked_words": 0, "suggestions": []}
    assert checker.calls == []


def test_missing_key_and_missing_clip(api, db):
    add_words(db, ["halo"])
    secrets.delete_secret("llm_api_key")
    r = api.post(URL)
    assert r.status_code == 409 and r.json()["error"]["code"] == "SECRET_MISSING"
    assert api.post("/api/v1/clips/999/check-subtitles").status_code == 404


def test_provider_failure_tells_the_user_why(api, db, monkeypatch):
    add_words(db, ["halo", "apa"])
    use(monkeypatch, FakeSubtitleChecker(fail_detail='HTTP 503: {"rahasia": "isi balasan"}'))
    r = api.post(URL)
    assert r.status_code == 502 and r.json()["error"]["code"] == "UPSTREAM_ERROR"
    message = r.json()["error"]["message"]
    assert "HTTP 503" in message and "rahasia" not in message
    assert json.dumps(r.json()).count("isi balasan") == 0
