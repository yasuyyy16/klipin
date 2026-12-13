"""T-013: GET/PATCH /settings + validasi 02-requirements.md §3. TC-041."""

import pytest

EXPECTED_KEYS = {
    "score_weights", "score_min_threshold", "score_llm_min", "chat_delay_ms", "chat_reaction_words",
    "live_segment_seconds", "live_block_minutes", "live_last_n_default_s", "max_heavy_jobs",
    "confirm_usage_over_min", "max_audio_minutes_per_job", "transcriber_provider", "transcribe_mode",
    "llm_provider", "llm_base_url", "llm_models", "kick_live_chat_enabled", "upload_default_mode",
    "upload_platforms_enabled", "caption_templates", "manual_upload_urls",
    "default_subtitle_style", "output_dir", "download_max_height", "secrets", "storage", "pricing_links",
    "queue_paused", "tts_voices", "automation",
}


def error(resp):
    assert resp.status_code == 400, resp.text
    return resp.json()["error"]


def test_get_has_every_key_like_api_example(api):
    body = api.get("/api/v1/settings").json()
    assert set(body) == EXPECTED_KEYS
    assert body["score_weights"] == {"audio": 0.3, "chat": 0.2, "llm": 0.5}
    assert body["kick_live_chat_enabled"] is False
    assert body["max_heavy_jobs"] == 1
    assert body["queue_paused"] is False


def test_tc041_weights_total_must_be_100(api):
    err = error(api.patch("/api/v1/settings",
                          json={"score_weights": {"audio": 0.3, "chat": 0.3, "llm": 0.5}}))
    assert err == {"code": "VALIDATION_ERROR", "message": "Total bobot harus 100%.",
                   "fields": {"score_weights": "Total bobot harus 100%."}}
    assert api.get("/api/v1/settings").json()["score_weights"]["chat"] == 0.2  # tidak berubah


def test_weights_within_tolerance_saved(api):
    resp = api.patch("/api/v1/settings",
                     json={"score_weights": {"audio": 0.3333, "chat": 0.3333, "llm": 0.3334}})
    assert resp.status_code == 200
    assert resp.json()["score_weights"]["llm"] == 0.3334


def test_patch_saves_and_returns_full_settings(api):
    resp = api.patch("/api/v1/settings", json={
        "chat_delay_ms": 12000, "max_heavy_jobs": 2, "chat_reaction_words": [" wkwk ", "gg"],
        "llm_models": {"judge_highlight": "model-a", "translate_lines": None,
                       "write_captions": None, "write_script": None, "animate_scene": None},
        "default_subtitle_style": "Sederhana", "kick_live_chat_enabled": True,
    })
    assert resp.status_code == 200
    body = resp.json()
    assert set(body) == EXPECTED_KEYS
    assert body["chat_delay_ms"] == 12000
    assert body["chat_reaction_words"] == ["wkwk", "gg"]
    assert body["llm_models"]["judge_highlight"] == "model-a"
    assert api.get("/api/v1/settings").json()["default_subtitle_style"] == "Sederhana"


@pytest.mark.parametrize(("payload", "field", "message"), [
    ({"chat_delay_ms": 30001}, "chat_delay_ms", "Jeda chat harus 0–30 detik."),
    ({"chat_delay_ms": -1}, "chat_delay_ms", "Jeda chat harus 0–30 detik."),
    ({"live_last_n_default_s": 10}, "live_last_n_default_s", "Pilih durasi antara 15 dan 180 detik."),
    ({"default_subtitle_style": "Tidak Ada"}, "default_subtitle_style",
     "Gaya Subtitle tidak ditemukan."),
])
def test_rule_messages(api, payload, field, message):
    err = error(api.patch("/api/v1/settings", json=payload))
    assert err["fields"] == {field: message}
    assert err["message"] == message


@pytest.mark.parametrize("payload", [
    {"score_weights": {"audio": 1.2, "chat": -0.2, "llm": 0}},
    {"score_weights": {"audio": 0.5, "chat": 0.5}},
    {"score_min_threshold": 101},
    {"max_heavy_jobs": 0},
    {"transcriber_provider": "whisper"},
    {"llm_provider": "openai"},
    {"llm_base_url": "ftp://bad"},
    {"upload_platforms_enabled": ["youtube", "twitter"]},
    {"manual_upload_urls": {"tiktok": "http://tiktok.com/upload"}},
    {"output_dir": "   "},
    {"secrets": {}},            # bagian baca-saja
    {"kunci_asing": 1},
    {"score_min_threshold": None},
    {"score_llm_min": 101},
])
def test_invalid_patch_rejected(api, payload):
    assert error(api.patch("/api/v1/settings", json=payload))["code"] == "VALIDATION_ERROR"


def test_patch_llm_provider_gemini_and_pricing_link(api):
    resp = api.patch("/api/v1/settings", json={"llm_provider": "gemini"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["llm_provider"] == "gemini"
    assert body["pricing_links"]["gemini"] == "https://ai.google.dev/pricing"


def test_patch_llm_provider_openai_compat_and_base_url(api):
    resp = api.patch(
        "/api/v1/settings",
        json={"llm_provider": "openai_compat", "llm_base_url": "http://localhost:20128/v1"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["llm_provider"] == "openai_compat"
    assert body["llm_base_url"] == "http://localhost:20128/v1"

    cleared = api.patch("/api/v1/settings", json={"llm_base_url": None})
    assert cleared.status_code == 200
    assert cleared.json()["llm_base_url"] is None


def test_output_dir_absolute_kept(api, tmp_path):
    target = str(tmp_path / "hasil")
    assert api.patch("/api/v1/settings", json={"output_dir": target}).json()[
        "output_dir"] == target


def test_get_llm_models_fake_and_real_dispatch(api, monkeypatch):
    from klipin.config import get_config
    from klipin.providers.llm import openai_compat

    fake_res = api.get("/api/v1/settings/llm-models")
    assert fake_res.status_code == 200
    assert fake_res.json()["ok"] is True
    assert len(fake_res.json()["models"]) >= 1

    monkeypatch.setenv("KLIPIN_PROVIDERS", "real")
    get_config.cache_clear()
    try:
        # Gemini tanpa API key mengembalikan ok=False aman tanpa 500
        no_key = api.get("/api/v1/settings/llm-models", params={"provider": "gemini"})
        assert no_key.status_code == 200
        assert no_key.json()["ok"] is False
        assert no_key.json()["models"] == []

        seen = {}

        def fake_list_models(api_key: str, base_url: str | None, **_kw):
            seen["api_key"] = api_key
            seen["base_url"] = base_url
            return [{"id": "OtakUntukIde", "label": "OtakUntukIde"}]

        monkeypatch.setattr(openai_compat, "list_models", fake_list_models)
        res = api.get(
            "/api/v1/settings/llm-models",
            params={"provider": "openai_compat", "base_url": "http://localhost:20128/v1"},
        )
        assert res.status_code == 200
        assert res.json() == {
            "ok": True,
            "provider": "openai_compat",
            "models": [{"id": "OtakUntukIde", "label": "OtakUntukIde"}],
            "error": None,
        }
        assert seen["base_url"] == "http://localhost:20128/v1"
    finally:
        get_config.cache_clear()


def test_score_llm_min_default_null_and_value(api):
    """BR-006 (keputusan #83): default 50, JSON null mematikan aturan, nilai disimpan."""
    assert api.get("/api/v1/settings").json()["score_llm_min"] == 50
    assert api.patch("/api/v1/settings", json={"score_llm_min": None}).json()["score_llm_min"] is None
    assert api.patch("/api/v1/settings", json={"score_llm_min": 60}).json()["score_llm_min"] == 60


def test_queue_paused_toggle(api):
    """Keputusan #85: tombol Jeda/Lanjutkan antrean menyimpan queue_paused."""
    assert api.patch("/api/v1/settings", json={"queue_paused": True}).json()["queue_paused"] is True
    assert api.get("/api/v1/settings").json()["queue_paused"] is True
    assert api.patch("/api/v1/settings", json={"queue_paused": False}).json()["queue_paused"] is False
    assert error(api.patch("/api/v1/settings", json={"queue_paused": None}))["fields"] == {
        "queue_paused": "Wajib diisi."}
