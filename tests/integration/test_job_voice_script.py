"""Job `voice_script`: suara per kalimat, cache, lanjut setelah gagal (FR-033, K-99)."""

import itertools
import wave

import pytest
from sqlalchemy import text

from klipin import script_video, secrets
from klipin.config import get_config
from klipin.providers.tts import SpeakerError
from klipin.providers.tts.fake import FakeSpeaker
from klipin.worker.loop import claim, run_job

URL = "/api/v1/scripts"
NARRATIONS = ["Halo semua. Ini gurita.", "Jantungnya tiga.", "Sampai jumpa!"]


class CountingSpeaker(FakeSpeaker):
    def __init__(self, fail_on: str | None = None) -> None:
        self.texts: list[str] = []
        self.fail_on = fail_on

    def speak(self, text, voice):
        self.texts.append(text)
        if text == self.fail_on:
            raise SpeakerError("HTTP 502: Bing TTS failed")
        return super().speak(text, voice)


@pytest.fixture(autouse=True)
def _llm_key(api):
    secrets.set_secret("llm_api_key", "sk-uji-12345678")


@pytest.fixture
def speaker(monkeypatch):
    spk = CountingSpeaker()
    monkeypatch.setattr(script_video, "get_speaker", lambda _engine: spk)
    return spk


def approved(api, narrations=NARRATIONS) -> dict:
    """Naskah `approved` dengan narasi yang diberikan."""
    idea = api.post(URL, json={"topic": "Gurita", "target_seconds": 30}).json()
    api.post(f"{URL}/{idea['id']}/write")
    scenes = [{"narration": n, "visual": "laut"} for n in narrations]
    assert api.patch(f"{URL}/{idea['id']}", json={"scenes": scenes}).status_code == 200
    resp = api.post(f"{URL}/{idea['id']}/approve")
    assert resp.status_code == 200, resp.text
    return resp.json()


def run_next(engine, heavy=False):
    ctx = claim(engine, heavy=heavy)
    assert ctx is not None
    run_job(ctx)
    with engine.connect() as conn:
        return conn.execute(text("SELECT * FROM jobs WHERE id = :i"), {"i": ctx.id}).mappings().one()


def make_voice(api, engine, script_id):
    resp = api.post(f"{URL}/{script_id}/voice")
    assert resp.status_code == 202, resp.text
    return run_next(engine)


def test_voice_created_per_sentence(api, engine, speaker):
    s = approved(api)
    before = api.get(f"{URL}/{s['id']}/video").json()
    assert before["voice_ready"] is False and before["total_ms"] is None
    job = make_voice(api, engine, s["id"])
    assert job["status"] == "succeeded", job["error_message"]
    assert speaker.texts == ["Halo semua.", "Ini gurita.", "Jantungnya tiga.", "Sampai jumpa!"]
    video = api.get(f"{URL}/{s['id']}/video").json()
    assert video["voice_ready"] is True
    scenes = video["scenes"]
    assert scenes[0]["start_ms"] == 0
    assert all(a["start_ms"] + a["duration_ms"] == b["start_ms"]
               for a, b in itertools.pairwise(scenes))
    assert video["total_ms"] == sum(x["duration_ms"] for x in scenes)
    # "Halo semua." + "Ini gurita." = 22 huruf x 60 ms, + jeda 200 + 400
    assert scenes[0]["duration_ms"] == pytest.approx(22 * 60 + 600, abs=60)


def test_scene_voice_can_be_played(api, engine, speaker, tmp_path):
    s = approved(api)
    url = f"/api/v1/media/scripts/{s['id']}/scenes/0/voice"
    assert api.get(url).status_code == 404
    make_voice(api, engine, s["id"])
    resp = api.get(url)
    assert resp.status_code == 200 and resp.headers["content-type"] == "audio/wav"
    path = tmp_path / "a.wav"
    path.write_bytes(resp.content)
    with wave.open(str(path)) as wav:
        ms = wav.getnframes() * 1000 / wav.getframerate()
    assert ms == pytest.approx(
        api.get(f"{URL}/{s['id']}/video").json()["scenes"][0]["duration_ms"], abs=1)
    assert api.get(f"/api/v1/media/scripts/{s['id']}/scenes/9/voice").status_code == 404


def test_second_run_uses_cache_and_edit_redoes_one_sentence(api, engine, speaker):
    s = approved(api)
    make_voice(api, engine, s["id"])
    speaker.texts.clear()
    make_voice(api, engine, s["id"])
    assert speaker.texts == []
    reopened = api.post(f"{URL}/{s['id']}/reopen").json()
    scenes = reopened["scenes"]
    scenes[0]["narration"] = "Halo kalian. Ini gurita."
    api.patch(f"{URL}/{s['id']}", json={"scenes": scenes})
    api.post(f"{URL}/{s['id']}/approve")
    assert api.get(f"{URL}/{s['id']}/video").json()["voice_ready"] is False
    make_voice(api, engine, s["id"])
    assert speaker.texts == ["Halo kalian."]
    # suara "Halo semua." tidak dipakai lagi: baris dan filenya dibersihkan
    files = list((get_config().klipin_home / "scripts" / str(s["id"]) / "voice").iterdir())
    assert len(files) == 4 and all(f.suffix == ".wav" for f in files)


def test_failure_keeps_finished_voices_and_retry_continues(api, engine, speaker):
    s = approved(api)
    speaker.fail_on = "Jantungnya tiga."
    job = make_voice(api, engine, s["id"])
    assert job["status"] == "failed"
    assert "HTTP 502" in job["error_message"] and "Bing" not in job["error_message"]
    video = api.get(f"{URL}/{s['id']}/video").json()
    assert video["last_error"] == job["error_message"]
    speaker.fail_on = None
    speaker.texts.clear()
    retry = api.post(f"/api/v1/jobs/{job['id']}/retry")
    assert retry.status_code in (200, 201, 202), retry.text
    assert run_next(engine)["status"] == "succeeded"
    assert speaker.texts == ["Jantungnya tiga.", "Sampai jumpa!"]
    assert api.get(f"{URL}/{s['id']}/video").json()["last_error"] is None


def test_cancel_keeps_script_usable(api, engine, speaker):
    s = approved(api)
    job_id = api.post(f"{URL}/{s['id']}/voice").json()["id"]
    ctx = claim(engine, heavy=False)
    api.post(f"/api/v1/jobs/{job_id}/cancel")
    ctx.cancel_event.set()
    run_job(ctx)
    video = api.get(f"{URL}/{s['id']}/video").json()
    assert video["active_job"] is None and speaker.texts == []
    assert api.post(f"{URL}/{s['id']}/voice").status_code == 202


def test_only_approved_scripts_and_one_job(api, engine, speaker):
    idea = api.post(URL, json={"topic": "Gurita"}).json()
    assert api.post(f"{URL}/{idea['id']}/voice").status_code == 409
    assert api.post(f"{URL}/999/voice").status_code == 404
    s = approved(api)
    assert api.post(f"{URL}/{s['id']}/voice").status_code == 202
    assert api.get(f"{URL}/{s['id']}/video").json()["active_job"]["job_type"] == "voice_script"
    again = api.post(f"{URL}/{s['id']}/voice")
    assert again.status_code == 409 and "sedang" in again.json()["error"]["message"]
    # naskah terkunci selama Job berjalan
    assert api.post(f"{URL}/{s['id']}/reopen").status_code == 409
    assert api.delete(f"{URL}/{s['id']}").status_code == 409


def test_narration_without_words_is_rejected(api, engine, speaker):
    s = approved(api, ["Halo.", "...", "Oke."])
    resp = api.post(f"{URL}/{s['id']}/voice")
    assert resp.status_code == 409 and "adegan 2" in resp.json()["error"]["message"]


def test_missing_key_explained(api, engine):
    s = approved(api)
    secrets.delete_secret("llm_api_key")
    resp = api.post(f"{URL}/{s['id']}/voice")
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "SECRET_MISSING"


def test_delete_script_removes_folder(api, engine, speaker):
    s = approved(api)
    make_voice(api, engine, s["id"])
    folder = get_config().klipin_home / "scripts" / str(s["id"])
    assert folder.is_dir()
    assert api.delete(f"{URL}/{s['id']}").status_code == 200
    assert not folder.exists()


def test_job_list_shows_script_title(api, engine, speaker):
    s = approved(api)
    api.post(f"{URL}/{s['id']}/voice")
    item = api.get("/api/v1/jobs").json()["items"][0]
    assert item["script_id"] == s["id"] and item["script_title"] == s["title"]


def test_voice_setting_changes_voice(api, engine, speaker):
    s = approved(api)
    make_voice(api, engine, s["id"])
    body = {"tts_voices": {"id": "edge-tts/id-ID-GadisNeural", "en": "edge-tts/en-US-AndrewNeural"}}
    assert api.patch("/api/v1/settings", json=body).json()["tts_voices"] == body["tts_voices"]
    assert api.get(f"{URL}/{s['id']}/video").json()["voice_ready"] is False
    assert api.patch("/api/v1/settings", json={"tts_voices": {"id": " ", "en": "x"}}
                     ).status_code == 400
