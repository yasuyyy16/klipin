"""T-056: CaptionWriter (Anthropic + Fake), POST/PATCH /clips/{id}/captions, cache & fallback. TC-062, TC-063."""

import json
from pathlib import Path

import anthropic
import httpx2
import pytest
from sqlalchemy import text

from klipin import secrets
from klipin.providers.llm import (
    CaptionInput,
    CaptionWriterError,
    FakeCaptionWriter,
    PlatformLimit,
)
from klipin.providers.llm.anthropic_captions import AnthropicCaptionWriter
from klipin.publishing import captions as captions_mod
from klipin.publishing import manual

PROVIDERS_DIR = Path(__file__).resolve().parents[1] / "fixtures" / "providers"


def _seed_clip(engine) -> int:
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO channels (id, platform, external_id, name) "
                 "VALUES (1, 'youtube', 'UCcap', 'KanalHoror')")
        )
        conn.execute(
            text(
                "INSERT INTO source_streams (id, channel_id, source_type, platform, source_url, "
                "title, status, duration_ms, detected_language) "
                "VALUES (1, 1, 'vod_url', 'youtube', 'https://youtu.be/cap1', 'Stream Horor', "
                "'ready', 60000, 'id')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO clips (id, source_stream_id, origin, status, start_ms, end_ms, "
                "category, title, layout_preset_id, subtitle_style_id, output_video_path, "
                "rendered_at, render_manifest) "
                "VALUES (1, 1, 'auto', 'rendered', 0, 30000, 'hype', 'Jumpscare paling brutal', "
                "1, 1, 'out.mp4', '2026-11-22T00:00:00Z', :rm)"
            ),
            {"rm": '{"manifest_version":1}'},
        )
        conn.execute(
            text(
                "INSERT INTO transcription_chunks (id, source_stream_id, chunk_index, start_ms, "
                "end_ms, status) VALUES (1, 1, 0, 0, 60000, 'done')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO transcript_segments (id, source_stream_id, chunk_id, start_ms, "
                "end_ms, speaker, language, text) "
                "VALUES (1, 1, 1, 1000, 5000, 'S1', 'id', 'gila kaget banget aku tadi')"
            )
        )
        for i, word in enumerate(("gila", "kaget", "banget", "aku", "tadi")):
            conn.execute(
                text(
                    "INSERT INTO transcript_words (source_stream_id, segment_id, start_ms, end_ms, "
                    "word, confidence) VALUES (1, 1, :a, :b, :w, 0.95)"
                ),
                {"a": 1000 + i * 600, "b": 1500 + i * 600, "w": word},
            )
    return 1


def test_tc062_generate_captions_youtube_and_tiktok_within_limits_and_cached(
    api, engine, memory_keyring, monkeypatch,
):
    secrets.set_secret("llm_api_key", "kunci-llm-uji")
    clip_id = _seed_clip(engine)
    fake = FakeCaptionWriter()
    monkeypatch.setattr(captions_mod, "get_caption_writer", lambda _eng: fake)

    resp = api.post(
        f"/api/v1/clips/{clip_id}/captions",
        json={"platforms": ["youtube", "tiktok"], "force": False},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert "warning" not in body
    drafts = body["caption_drafts"]

    yt = drafts["youtube"]
    assert yt["edited"] is False
    assert 1 <= len(yt["title"]) <= manual.TITLE_MAX_CHARS
    assert "<" not in yt["title"] and ">" not in yt["title"]
    assert 1 <= len(yt["caption"]) <= manual.CAPTION_MAX_CHARS["youtube"]
    assert 3 <= len(yt["hashtags"]) <= 8
    assert all(manual.HASHTAG_RE.match(t) for t in yt["hashtags"])

    tt = drafts["tiktok"]
    assert tt["edited"] is False
    assert 1 <= len(tt["caption"]) <= manual.CAPTION_MAX_CHARS["tiktok"]
    assert 3 <= len(tt["hashtags"]) <= 8
    assert all(manual.HASHTAG_RE.match(t) for t in tt["hashtags"])
    assert fake.calls == [["youtube", "tiktok"]]

    # Panggilan kedua tanpa force memakai cache tanpa memanggil LLM lagi.
    resp2 = api.post(
        f"/api/v1/clips/{clip_id}/captions",
        json={"platforms": ["youtube", "tiktok"], "force": False},
    )
    assert resp2.status_code == 200
    assert resp2.json()["caption_drafts"]["tiktok"] == tt
    assert fake.calls == [["youtube", "tiktok"]]


def test_tc063_patch_caption_sets_edited_and_not_overwritten_without_force(
    api, engine, memory_keyring, monkeypatch,
):
    secrets.set_secret("llm_api_key", "kunci-llm-uji")
    clip_id = _seed_clip(engine)
    fake = FakeCaptionWriter()
    monkeypatch.setattr(captions_mod, "get_caption_writer", lambda _eng: fake)

    patched = api.patch(
        f"/api/v1/clips/{clip_id}/captions",
        json={
            "tiktok": {
                "caption": "POV: jumpscare jam 3 pagi",
                "hashtags": ["#fyp", "#horor"],
            }
        },
    )
    assert patched.status_code == 200
    tt_edited = patched.json()["caption_drafts"]["tiktok"]
    assert tt_edited["caption"] == "POV: jumpscare jam 3 pagi"
    assert tt_edited["hashtags"] == ["#fyp", "#horor"]
    assert tt_edited["edited"] is True

    # POST tanpa force tidak menimpa TikTok (edited=true), tetapi tetap membuat YouTube.
    gen = api.post(
        f"/api/v1/clips/{clip_id}/captions",
        json={"platforms": ["tiktok", "youtube"], "force": False},
    )
    assert gen.status_code == 200
    drafts = gen.json()["caption_drafts"]
    assert drafts["tiktok"] == tt_edited
    assert drafts["youtube"]["edited"] is False
    assert fake.calls == [["youtube"]]

    # POST dengan force=true menimpa ulang TikTok dan menyetel edited=false.
    forced = api.post(
        f"/api/v1/clips/{clip_id}/captions",
        json={"platforms": ["tiktok"], "force": True},
    )
    assert forced.status_code == 200
    assert forced.json()["caption_drafts"]["tiktok"]["edited"] is False
    assert forced.json()["caption_drafts"]["tiktok"]["caption"] != "POV: jumpscare jam 3 pagi"
    assert fake.calls == [["youtube"], ["tiktok"]]


def test_caption_fallback_when_key_missing_or_llm_fails(
    api, engine, memory_keyring, monkeypatch,
):
    clip_id = _seed_clip(engine)

    # 1) API key LLM belum diisi -> 200 dengan template bawaan + warning
    r_nokey = api.post(
        f"/api/v1/clips/{clip_id}/captions",
        json={"platforms": ["youtube", "tiktok"], "force": False},
    )
    assert r_nokey.status_code == 200
    b_nokey = r_nokey.json()
    assert b_nokey["warning"] == "Draf otomatis tidak tersedia."
    assert b_nokey["caption_drafts"]["tiktok"]["caption"] == "Jumpscare paling brutal | Klip dari KanalHoror"

    # 2) API key ada, tetapi writer gagal -> tetap 200 dengan template bawaan + warning
    secrets.set_secret("llm_api_key", "kunci-llm-uji")
    failing = FakeCaptionWriter(fail_times=2)
    monkeypatch.setattr(captions_mod, "get_caption_writer", lambda _eng: failing)
    r_fail = api.post(
        f"/api/v1/clips/{clip_id}/captions",
        json={"platforms": ["tiktok"], "force": False},
    )
    assert r_fail.status_code == 200
    assert r_fail.json()["warning"] == "Draf otomatis tidak tersedia."
    assert r_fail.json()["caption_drafts"]["tiktok"]["caption"] == (
        "Jumpscare paling brutal | Klip dari KanalHoror"
    )


def test_patch_captions_validation_errors(api, engine):
    clip_id = _seed_clip(engine)

    r_empty = api.patch(f"/api/v1/clips/{clip_id}/captions", json={})
    assert r_empty.status_code == 400

    r_title = api.patch(
        f"/api/v1/clips/{clip_id}/captions",
        json={"youtube": {"title": "<script>alert(1)</script>"}},
    )
    assert r_title.status_code == 400

    r_cap = api.patch(
        f"/api/v1/clips/{clip_id}/captions",
        json={"tiktok": {"caption": "x" * 2001}},
    )
    assert r_cap.status_code == 400

    r_tag = api.patch(
        f"/api/v1/clips/{clip_id}/captions",
        json={"tiktok": {"hashtags": ["tanpapagar"]}},
    )
    assert r_tag.status_code == 400


def test_anthropic_caption_writer_contract_retry_and_parse():
    invalid_body = json.loads((PROVIDERS_DIR / "anthropic_captions_invalid.json").read_text("utf-8"))
    success_body = json.loads((PROVIDERS_DIR / "anthropic_captions_success.json").read_text("utf-8"))
    responses = [
        httpx2.Response(200, json=invalid_body),
        httpx2.Response(200, json=success_body),
    ]
    seen_requests: list[dict] = []

    def handler(request: httpx2.Request) -> httpx2.Response:
        seen_requests.append(json.loads(request.content.decode("utf-8")))
        return responses.pop(0)

    client = anthropic.Anthropic(
        api_key="sk-ant-uji",
        http_client=httpx2.Client(transport=httpx2.MockTransport(handler)),
        max_retries=0,
    )
    writer = AnthropicCaptionWriter("sk-ant-uji", "claude-uji", client=client, sleep=lambda _s: None)
    inp = CaptionInput(
        transcript="gila kaget banget aku tadi",
        title="Jumpscare brutal",
        channel_name="KanalHoror",
        category="hype",
        language="id",
        platforms=[
            PlatformLimit("youtube", caption_max=5000, title_max=100),
            PlatformLimit("tiktok", caption_max=2000),
        ],
    )
    out = writer.write(inp)
    assert len(seen_requests) == 2  # percobaan 1 invalid (<3 hashtag), percobaan 2 sukses
    assert set(out.keys()) == {"youtube", "tiktok"}
    assert out["youtube"].title == "Jumpscare paling bikin kaget di stream malam ini"
    assert len(out["youtube"].hashtags) == 4
    assert len(out["tiktok"].hashtags) == 4

    # Dua kali invalid berturut-turut -> CaptionWriterError
    always_invalid = anthropic.Anthropic(
        api_key="sk-ant-uji",
        http_client=httpx2.Client(
            transport=httpx2.MockTransport(lambda _r: httpx2.Response(200, json=invalid_body))
        ),
        max_retries=0,
    )
    bad_writer = AnthropicCaptionWriter(
        "sk-ant-uji", "claude-uji", client=always_invalid, sleep=lambda _s: None
    )
    with pytest.raises(CaptionWriterError):
        bad_writer.write(inp)
