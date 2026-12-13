"""Alur otomatis video faceless (FR-035, K-101): jadwal, langkah, gagal, lanjut, dan unggah."""

from datetime import datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from klipin import automation, script_video, secrets
from klipin.config import get_config
from klipin.db.migrate import upgrade
from klipin.db.models import AutomationRun, Script, Upload
from klipin.db.session import make_engine
from klipin.media import hyperframes
from klipin.providers.llm.base import ScriptWriterError
from klipin.providers.llm.fake import FakeScriptWriter
from klipin.providers.tts import SpeakerError
from klipin.providers.tts.fake import FakeSpeaker
from klipin.publishing import registry, tokens
from klipin.publishing.base import PublisherError
from klipin.publishing.fake import FakePublisher
from klipin.worker import loop
from klipin.worker.handlers import upload as upload_handler
from tests.integration.test_migration_longer_clips import downgrade
from tests.integration.test_migration_longer_clips import run as execute

URL = "/api/v1/automation"
SETTINGS = {"enabled": True, "days": [0], "times": ["19:00"], "theme": "", "require_approval": True,
            "platforms": ["youtube", "tiktok"], "youtube_visibility": "private", "language": "id",
            "target_seconds": 30, "palette": "forest"}
MONDAY = datetime(2026, 12, 14, 19, 0)


@pytest.fixture
def ready(api, engine, monkeypatch):
    """Akun YouTube dan TikTok palsu terhubung, satu ide di daftar, alur aktif."""
    for key in ("GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET", "TIKTOK_CLIENT_KEY",
                "TIKTOK_CLIENT_SECRET"):
        monkeypatch.setenv(key, "x")
    get_config.cache_clear()
    monkeypatch.setattr(upload_handler, "sleep", lambda s: None)
    secrets.set_secret("llm_api_key", "sk-uji-12345678")
    with engine.begin() as conn:
        for acc, platform in ((1, "youtube"), (2, "tiktok")):
            ref = f"klipin/{platform}/{acc}"
            conn.execute(text(
                "INSERT INTO upload_accounts (id, platform, external_account_id, display_name, "
                "keyring_ref, scopes, is_default) VALUES (:i, :p, :e, :n, :r, 's', 1)"),
                {"i": acc, "p": platform, "e": str(acc), "n": f"Akun {platform}", "r": ref})
            tokens.save_tokens(ref, {"access_token": "t"})
    save(api)
    api.post("/api/v1/scripts", json={"topic": "Kenapa langit biru", "target_seconds": 30})
    return api


def save(api, **over):
    resp = api.patch("/api/v1/settings", json={"automation": {**SETTINGS, **over}})
    assert resp.status_code == 200, resp.text


def run_jobs(engine):
    for heavy in (False, True):
        while (ctx := loop.claim(engine, heavy=heavy)) is not None:
            loop.run_job(ctx)


def drive(engine, until=("waiting", "succeeded", "failed", "cancelled"), limit=80) -> AutomationRun:
    """Jalankan pengatur alur dan Worker bergantian sampai putaran terakhir berhenti."""
    for _ in range(limit):
        automation.tick(engine, MONDAY - timedelta(days=3))  # jauh dari jadwal mana pun
        run_jobs(engine)
        row = last(engine)
        if row.status in until:
            return row
    raise AssertionError(f"putaran tidak selesai: {row.step} {row.status} {row.error_message}")


def last(engine) -> AutomationRun:
    with Session(engine, expire_on_commit=False) as s:
        return s.query(AutomationRun).order_by(AutomationRun.id.desc()).first()


def start(api):
    resp = api.post(f"{URL}/runs")
    assert resp.status_code == 202, resp.text
    return resp.json()["runs"][0]


def act(api, run_id, action):
    return api.post(f"{URL}/runs/{run_id}/{action}")


def uploads(engine) -> list[tuple]:
    with Session(engine) as s:
        return [(u.platform, u.mode, u.status) for u in s.query(Upload).order_by(Upload.id)]


def test_full_run_waits_for_approval_then_uploads(ready, engine):
    run = start(ready)
    assert ready.post(f"{URL}/runs").status_code == 409  # satu putaran dulu
    row = drive(engine)
    assert (row.step, row.status) == ("approve", "waiting"), row.error_message
    shown = ready.get(URL).json()["runs"][0]
    assert shown["script"]["output"]["duration_ms"] > 0 and shown["uploads"] == []
    assert uploads(engine) == []  # belum ada yang terkirim sebelum disetujui
    assert act(ready, run["id"], "approve").status_code == 200
    assert act(ready, run["id"], "approve").status_code == 409  # klik kedua
    assert drive(engine, until=("succeeded", "failed")).status == "succeeded"
    assert sorted(uploads(engine)) == [("tiktok", "manual", "pending"), ("youtube", "auto", "uploaded")]
    shown = {u["platform"]: u for u in ready.get(URL).json()["runs"][0]["uploads"]}
    assert shown["youtube"]["visibility"] == "private" and shown["youtube"]["external_url"]
    assert shown["tiktok"]["draft_sent"] is True and shown["tiktok"]["caption_full"]
    with Session(engine) as s:
        script = s.query(Script).one()
        assert script.palette == "forest" and script.status == "approved"
        # tanda cek fakta dijawab dengan versi aman dari AI
        assert script.scenes[1]["narration"] == "Banyak orang salah menjawabnya."


def test_without_approval_goes_straight_to_upload(ready, engine):
    save(ready, require_approval=False, platforms=["youtube"], youtube_visibility="public")
    start(ready)
    assert drive(engine).status == "succeeded"
    assert uploads(engine) == [("youtube", "auto", "uploaded")]
    item = ready.get("/api/v1/uploads").json()["items"][0]
    assert item["clip_id"] is None and item["script_id"] and item["clip_title"]


def test_rejecting_keeps_video_and_sends_nothing(ready, engine):
    run = start(ready)
    drive(engine)
    assert act(ready, run["id"], "cancel").status_code == 200
    automation.tick(engine)
    run_jobs(engine)
    assert last(engine).status == "cancelled" and uploads(engine) == []
    assert ready.get(URL).json()["runs"][0]["script"]["output"]


def test_changed_video_cannot_be_approved(ready, engine):
    run = start(ready)
    drive(engine)
    script_id = last(engine).script_id
    styles = ready.get("/api/v1/subtitle-styles").json()["items"]
    ready.patch(f"/api/v1/scripts/{script_id}/video", json={"subtitle_style_id": styles[-1]["id"]})
    resp = act(ready, run["id"], "approve")
    assert resp.status_code == 409 and "Render ulang" in resp.json()["error"]["message"]


def test_failed_step_retried_once_then_resumed(ready, engine, monkeypatch):
    class Broken(FakeSpeaker):
        calls = 0

        def speak(self, text, voice):
            Broken.calls += 1
            raise SpeakerError("HTTP 502: mati")

    real = script_video.get_speaker
    monkeypatch.setattr(script_video, "get_speaker", lambda _e: Broken())
    run = start(ready)
    row = drive(engine)
    assert (row.step, row.status, Broken.calls) == ("voice", "failed", 2)
    assert "HTTP 502" in row.error_message
    monkeypatch.setattr(script_video, "get_speaker", real)
    assert act(ready, run["id"], "resume").status_code == 200
    assert drive(engine).status == "waiting"
    with Session(engine) as s:
        assert s.query(Script).count() == 1  # naskahnya tidak dibuat ulang


def test_script_failure_reported(ready, engine, monkeypatch):
    from klipin import scripts

    class Down(FakeScriptWriter):
        def write(self, inp):
            raise ScriptWriterError(detail="HTTP 503: habis")

    monkeypatch.setattr(scripts, "get_script_writer", lambda _e: Down())
    start(ready)
    row = drive(engine)
    assert (row.step, row.status) == ("script", "failed") and "HTTP 503" in row.error_message


def test_worker_restart_continues_without_duplicates(ready, engine):
    start(ready)
    for _ in range(4):
        automation.tick(engine)
        run_jobs(engine)
    before = last(engine)
    assert before.status == "running"
    # Worker mati saat Job berjalan: Job-nya ditandai gagal, lalu langkahnya diulang sekali
    automation.tick(engine)
    with engine.begin() as conn:
        conn.execute(text("UPDATE jobs SET status = 'failed', error_message = 'Terhenti' "
                          "WHERE status = 'queued'"))
    assert drive(engine).status == "waiting"
    with Session(engine) as s:
        assert s.query(AutomationRun).count() == 1 and s.query(Script).count() == 1


def test_partial_upload_failure_never_reuploads_the_successful_one(ready, engine, monkeypatch):
    broken = {"on": True}

    class Picky(FakePublisher):
        def publish(self, request, store, hooks):
            if self.platform == "tiktok" and broken["on"]:
                raise PublisherError("Kotak masuk TikTok penuh.")
            return super().publish(request, store, hooks)

    monkeypatch.setattr(registry, "get_publisher", lambda platform, cfg=None: Picky(platform))
    save(ready, require_approval=False)
    run = start(ready)
    row = drive(engine)
    assert row.status == "failed" and "TikTok penuh" in row.error_message
    assert [u for u in uploads(engine) if u[0] == "youtube"] == [("youtube", "auto", "uploaded")]
    broken["on"] = False
    act(ready, run["id"], "resume")
    assert drive(engine).status == "succeeded"
    sent = uploads(engine)
    assert len([u for u in sent if u[0] == "youtube"]) == 1
    assert ("tiktok", "manual", "pending") in sent


def test_theme_used_when_ideas_run_out(ready, engine, monkeypatch):
    from klipin import scripts

    for item in ready.get("/api/v1/scripts").json()["items"]:
        ready.delete(f"/api/v1/scripts/{item['id']}")
    start(ready)
    row = drive(engine)
    assert row.status == "failed" and "Tema kanal" in row.error_message
    save(ready, theme="fakta hewan laut", target_seconds=45)
    with Session(engine) as s:
        s.add(Script(topic="lama", title="Gurita", status="rejected", scenes=[{"narration": "x"}]))
        s.commit()
    writer = FakeScriptWriter()
    monkeypatch.setattr(scripts, "get_script_writer", lambda _e: writer)
    act(ready, row.id, "resume")
    assert drive(engine).status == "waiting"
    assert "fakta hewan laut" in writer.calls[0].topic and "Gurita" in writer.calls[0].notes
    assert writer.calls[0].target_seconds == 45
    with Session(engine) as s:
        script = s.get(Script, last(engine).script_id)
        assert script.topic == script.title and script.notes == ""


def test_problems_stop_before_anything_is_made(ready, engine, monkeypatch):
    with engine.begin() as conn:
        conn.execute(text("UPDATE upload_accounts SET account_status='needs_reauth' WHERE id = 1"))
    monkeypatch.setattr(hyperframes, "available", lambda: False)
    problems = ready.get(URL).json()["problems"]
    assert any("YouTube kedaluwarsa" in p for p in problems) and any("pnpm" in p for p in problems)
    assert ready.post(f"{URL}/runs").status_code == 409
    with Session(engine) as s:  # putaran terjadwal berhenti di langkah pertama
        s.add(AutomationRun(trigger="schedule", scheduled_for="2026-12-07T19:00"))
        s.commit()
    row = drive(engine)
    assert (row.step, row.status) == ("idea", "failed") and row.script_id is None


def test_cancel_stops_active_job(ready, engine):
    run = start(ready)
    while last(engine).step != "voice":
        automation.tick(engine)
    automation.tick(engine)  # Job suara masuk antrean
    assert act(ready, run["id"], "cancel").status_code == 200
    with engine.connect() as conn:
        assert conn.execute(text("SELECT status FROM jobs")).scalars().all() == ["cancelled"]
    assert act(ready, run["id"], "resume").status_code == 409


def test_job_cancelled_by_user_is_not_restarted(ready, engine):
    start(ready)
    while last(engine).step != "voice":
        automation.tick(engine)
    automation.tick(engine)
    with engine.connect() as conn:
        job_id = conn.execute(text("SELECT id FROM jobs")).scalar()
    ready.post(f"/api/v1/jobs/{job_id}/cancel")
    row = drive(engine)
    assert row.status == "failed" and "dibatalkan" in row.error_message


# ---------- jadwal ----------

def test_slots():
    days, times = [0, 2], ["08:00", "19:00"]
    assert automation.latest_slot(MONDAY, days, times) == MONDAY
    assert automation.latest_slot(MONDAY + timedelta(hours=11), days, times) == MONDAY
    assert automation.latest_slot(MONDAY + timedelta(hours=13), days, times) is None  # lewat 12 jam
    assert automation.next_slot(MONDAY, days, times) == datetime(2026, 12, 16, 8, 0)
    assert automation.next_slot(MONDAY - timedelta(minutes=1), days, times) == MONDAY


@pytest.fixture
def scheduled(ready, engine):
    with engine.begin() as conn:  # seolah jadwal disimpan jauh sebelum waktunya
        conn.execute(text("UPDATE settings SET updated_at = '2026-12-01T00:00:00Z' "
                          "WHERE key = 'automation'"))
    return ready


def runs(engine) -> list[str]:
    with Session(engine) as s:
        return [r.scheduled_for for r in s.query(AutomationRun).order_by(AutomationRun.id)]


def test_schedule_creates_one_run_per_slot(scheduled, engine):
    with Session(engine) as s:
        automation.schedule(s, MONDAY - timedelta(minutes=1))
        assert runs(engine) == []
        for now in (MONDAY, MONDAY + timedelta(minutes=5), MONDAY - timedelta(minutes=2),
                    MONDAY + timedelta(hours=3)):  # jam PC sempat mundur
            automation.schedule(s, now)
    assert runs(engine) == ["2026-12-14T19:00"]


def test_schedule_off_or_just_saved_does_nothing(ready, engine):
    with engine.begin() as conn:  # disimpan setelah jam jadwal lewat
        conn.execute(text("UPDATE settings SET updated_at = '2026-12-20T00:00:00Z' "
                          "WHERE key = 'automation'"))
    with Session(engine) as s:
        automation.schedule(s, MONDAY + timedelta(hours=1))
    save(ready, enabled=False)
    with Session(engine) as s:
        automation.schedule(s, datetime.now())
    assert runs(engine) == []


@pytest.mark.parametrize("bad", [
    {"days": []}, {"days": [7]}, {"days": [1, 1]}, {"times": []}, {"times": ["25:00"]},
    {"times": ["7:00"]}, {"platforms": []}, {"platforms": ["instagram"]}, {"theme": "x" * 151},
    {"youtube_visibility": "followers"}, {"asing": 1},
])
def test_settings_validated(api, bad):
    assert api.patch("/api/v1/settings", json={"automation": {**SETTINGS, **bad}}).status_code == 400


# ---------- migrasi ----------

def test_migration_keeps_uploads(tmp_path):
    db = make_engine(tmp_path / "lama")
    upgrade(db, "0017")
    execute(db, "INSERT INTO source_streams (id, source_type, platform, source_url, title) "
                "VALUES (1, 'vod_url', 'youtube', 'https://youtu.be/x', 'S')")
    execute(db, "INSERT INTO clips (id, source_stream_id, origin, status, start_ms, end_ms, "
                "layout_preset_id, subtitle_style_id) VALUES (1, 1, 'auto', 'approved', 0, 60000, 1, 1)")
    execute(db, "INSERT INTO uploads (clip_id, platform) VALUES (1, 'tiktok')")
    execute(db, "INSERT INTO scripts (id, topic) VALUES (1, 'Gurita')")
    upgrade(db)
    execute(db, "INSERT INTO uploads (script_id, platform) VALUES (1, 'tiktok')")
    for bad in ("INSERT INTO uploads (platform) VALUES ('tiktok')",
                "INSERT INTO uploads (clip_id, script_id, platform) VALUES (1, 1, 'facebook')",
                "INSERT INTO uploads (script_id, platform) VALUES (1, 'tiktok')",
                "INSERT INTO automation_runs (trigger) VALUES ('schedule')"):
        with pytest.raises(IntegrityError):
            execute(db, bad)
    downgrade(db, "0017")
    with db.connect() as conn:
        assert conn.exec_driver_sql("SELECT clip_id FROM uploads").scalars().all() == [1]
        with pytest.raises(IntegrityError):
            conn.exec_driver_sql("INSERT INTO uploads (platform) VALUES ('tiktok')")
    db.dispose()


def test_topic_of_stopped_run_is_not_reused_as_idea(ready, engine):
    for item in ready.get("/api/v1/scripts").json()["items"]:
        ready.delete(f"/api/v1/scripts/{item['id']}")
    save(ready, theme="fakta kopi")
    run = start(ready)
    while last(engine).step != "script":
        automation.tick(engine)
    assert ready.get("/api/v1/scripts").json()["items"][0]["topic"] == "Topik dari tema: fakta kopi"
    act(ready, run["id"], "cancel")
    assert ready.get("/api/v1/scripts").json()["items"] == []
    # putaran gagal yang ditinggal: naskahnya milik putaran itu, bukan ide untuk putaran berikutnya
    start(ready)
    while last(engine).step != "script":
        automation.tick(engine)
    with engine.begin() as conn:
        conn.execute(text("UPDATE automation_runs SET status = 'failed' WHERE status = 'running'"))
    left = last(engine).script_id
    start(ready)
    assert drive(engine).script_id != left
