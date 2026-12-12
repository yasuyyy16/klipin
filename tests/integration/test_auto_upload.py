"""FR-020 Unggah otomatis lewat FakePublisher: Unggahan auto, Job upload, retry & alih manual (TC-058, TC-061)."""

import json

import httpx
import pytest
import respx
from sqlalchemy import text

from klipin.config import get_config
from klipin.publishing import registry, tokens, youtube
from klipin.publishing.base import PublisherError, PublisherTransientError
from klipin.publishing.fake import FakePublisher
from klipin.worker import loop
from klipin.worker.handlers import upload as upload_handler


@pytest.fixture
def rendered(engine, home, memory_keyring, monkeypatch):
    for key, val in (("GOOGLE_OAUTH_CLIENT_ID", "gid"), ("GOOGLE_OAUTH_CLIENT_SECRET", "gsec"),
                     ("TIKTOK_CLIENT_KEY", "tk"), ("TIKTOK_CLIENT_SECRET", "tsec")):
        monkeypatch.setenv(key, val)
    get_config.cache_clear()
    monkeypatch.setattr(upload_handler, "sleep", lambda s: None)
    mp4 = home / "output" / "klip.mp4"
    mp4.parent.mkdir(parents=True, exist_ok=True)
    mp4.write_bytes(b"mp4-bytes")
    manifest = json.dumps({"manifest_version": 1, "output": {"duration_ms": 30_000}})
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO source_streams (id, source_type, platform, source_url, title, "
                          "status, duration_ms) VALUES (1, 'vod_url', 'youtube', 'https://youtu.be/x', "
                          "'Stream Horor', 'ready', 90000)"))
        conn.execute(text(
            "INSERT INTO clips (id, source_stream_id, origin, status, start_ms, end_ms, "
            "layout_preset_id, subtitle_style_id, title, output_video_path, rendered_at, "
            "render_manifest) VALUES (1, 1, 'auto', 'rendered', 0, 30000, 1, 2, 'Jumpscare', :mp4, "
            "'2026-12-12T00:00:00Z', :rm)"), {"mp4": str(mp4), "rm": manifest})
        for acc_id, platform, ext in ((1, "youtube", "UC1"), (2, "tiktok", "tt1")):
            conn.execute(text(
                "INSERT INTO upload_accounts (id, platform, external_account_id, display_name, "
                "keyring_ref, scopes) VALUES (:id, :p, :ext, :name, :ref, 's')"),
                {"id": acc_id, "p": platform, "ext": ext, "name": f"Akun {platform}",
                 "ref": f"klipin/{platform}/{ext}"})
            tokens.save_tokens(f"klipin/{platform}/{ext}", {"access_token": f"tok-{platform}"})
    return engine


def _send(api, *items):
    return api.post("/api/v1/clips/1/uploads", json={"items": list(items)})


def _auto(platform: str, caption: str = "Caption", **extra) -> dict:
    item = {"platform": platform, "mode": "auto", "caption": caption, "hashtags": ["#horor"], **extra}
    if platform == "youtube":
        item.setdefault("title", "Judul YT")
    return item


def _run_queued(engine) -> None:
    while (ctx := loop.claim(engine, heavy=False)) is not None:
        loop.run_job(ctx)


def _upload(engine, upload_id: int) -> dict:
    with engine.connect() as conn:
        return dict(conn.execute(text("SELECT * FROM uploads WHERE id = :id"),
                                 {"id": upload_id}).mappings().one())


def _job_for(engine, upload_id: int) -> dict:
    with engine.connect() as conn:
        return dict(conn.execute(text("SELECT * FROM jobs WHERE upload_id = :id ORDER BY id DESC"),
                                 {"id": upload_id}).mappings().first())


def test_dialog_reports_auto_availability_and_visibility(api, rendered):
    by_p = {p["platform"]: p for p in api.get("/api/v1/clips/1/upload-dialog").json()["platforms"]}
    yt = by_p["youtube"]
    assert yt["auto_available"] is True and yt["auto_blockers"] == []
    assert yt["visibility_options"] == ["private", "unlisted", "public"] and yt["draft"] is False
    tt = by_p["tiktok"]
    assert tt["visibility_options"] == [] and tt["draft"] is True
    assert by_p["facebook"]["auto_blockers"] == ["PLATFORM_NOT_CONFIGURED"]


def test_duration_over_platform_limit_blocks_auto(api, rendered):
    manifest = json.dumps({"manifest_version": 1, "output": {"duration_ms": 200_000}})
    with rendered.begin() as conn:
        conn.execute(text("UPDATE clips SET render_manifest = :rm WHERE id = 1"), {"rm": manifest})
    by_p = {p["platform"]: p for p in api.get("/api/v1/clips/1/upload-dialog").json()["platforms"]}
    assert by_p["youtube"]["auto_blockers"] == ["DURATION_EXCEEDS_LIMIT"]
    assert by_p["tiktok"]["auto_available"] is True
    res = _send(api, _auto("youtube"))
    assert res.status_code == 409
    assert res.json()["error"] == {"code": "AUTO_NOT_AVAILABLE",
                                   "message": "Durasi klip melebihi batas YouTube."}


def test_dialog_asks_platform_limits_once_per_platform(api, rendered, monkeypatch):
    """Batas TikTok lewat jaringan: saat TikTok mati, dialog tidak menunggu dua kali."""
    calls = []

    def down(self, toks):
        calls.append(self.platform)
        raise PublisherTransientError("timeout")

    monkeypatch.setattr(FakePublisher, "limits", down)
    assert api.get("/api/v1/clips/1/upload-dialog").status_code == 200
    assert sorted(calls) == ["tiktok", "youtube"]


def test_visibility_outside_options_rejected(api, rendered):
    res = _send(api, _auto("tiktok", visibility="public"))
    assert res.status_code == 400
    assert res.json()["error"]["fields"] == {
        "items[0].visibility": "Visibilitas ini tidak diizinkan untuk TikTok."}


def test_sent_draft_waits_for_user_to_post(api, rendered):
    """Draf di Kotak masuk TikTok belum terposting: caption disalin dan ditandai seperti Unggahan manual."""
    uid = _send(api, _auto("tiktok")).json()["uploads"][0]["id"]
    _run_queued(rendered)
    assert _job_for(rendered, uid)["status"] == "succeeded"
    tt = api.get("/api/v1/clips/1/upload-dialog").json()["platforms"][1]["existing_upload"]
    assert (tt["id"], tt["mode"], tt["status"], tt["draft_sent"]) == (uid, "manual", "pending", True)
    assert tt["account_name"] == "Akun tiktok" and tt["package"]["caption_full"] == "Caption\n\n#horor"
    done = api.post(f"/api/v1/uploads/{uid}/mark-posted", json={})
    assert done.status_code == 200 and done.json()["status"] == "uploaded"


def test_plain_manual_upload_is_not_a_draft(api, rendered):
    res = _send(api, {"platform": "tiktok", "mode": "manual", "caption": "x", "hashtags": []})
    assert res.json()["uploads"][0]["draft_sent"] is False


def test_failed_draft_switched_to_manual_is_not_a_sent_draft(api, rendered, monkeypatch):
    _fail_after_session(monkeypatch)
    uid = _send(api, _auto("tiktok")).json()["uploads"][0]["id"]
    _run_queued(rendered)
    assert api.post(f"/api/v1/uploads/{uid}/switch-manual").json()["draft_sent"] is False


def test_tc058_parallel_auto_uploads_fail_independently(api, rendered):
    res = _send(api, _auto("youtube"), _auto("tiktok", caption="Gagal [fake-gagal]"))
    assert res.status_code == 201, res.text
    yt, tt = res.json()["uploads"]
    assert yt["mode"] == "auto" and yt["status"] == "pending" and yt["visibility"] == "private"
    assert yt["job"]["job_type"] == "upload" and yt["job"]["is_heavy"] is False
    assert tt["job"]["id"] != yt["job"]["id"]

    _run_queued(rendered)
    done, failed = _upload(rendered, yt["id"]), _upload(rendered, tt["id"])
    assert done["status"] == "uploaded"
    assert done["external_post_id"] == f"fake-youtube-{yt['id']}"
    assert done["external_url"] == f"https://youtu.be/fake-youtube-{yt['id']}"
    assert done["posted_as_private"] == 0 and done["attempts"] == 1
    assert failed["status"] == "failed"
    assert failed["error_message"] == "Unggahan ditolak platform (palsu)."
    assert _job_for(rendered, yt["id"])["status"] == "succeeded"
    assert _job_for(rendered, tt["id"])["status"] == "failed"


def test_tc061_auth_error_marks_account_needs_reauth(api, rendered):
    uid = _send(api, _auto("youtube", caption="x [fake-auth]")).json()["uploads"][0]["id"]
    _run_queued(rendered)
    row = _upload(rendered, uid)
    assert row["status"] == "failed"
    assert row["error_message"] == "Koneksi YouTube kedaluwarsa. Hubungkan ulang di Pengaturan."
    with rendered.connect() as conn:
        assert conn.execute(text("SELECT account_status FROM upload_accounts WHERE id = 1")
                            ).scalar() == "needs_reauth"
    by_p = {p["platform"]: p for p in api.get("/api/v1/clips/1/upload-dialog").json()["platforms"]}
    assert by_p["youtube"]["auto_blockers"] == ["ACCOUNT_NEEDS_REAUTH"]
    retry = api.post(f"/api/v1/uploads/{uid}/retry")
    assert retry.status_code == 409 and retry.json()["error"]["code"] == "AUTO_NOT_AVAILABLE"


def test_missing_token_is_treated_as_expired(api, rendered):
    tokens.delete_tokens("klipin/tiktok/tt1")
    uid = _send(api, _auto("tiktok")).json()["uploads"][0]["id"]
    _run_queued(rendered)
    assert _upload(rendered, uid)["error_message"] == (
        "Koneksi TikTok kedaluwarsa. Hubungkan ulang di Pengaturan.")


def test_transient_errors_retried_until_success(api, rendered, monkeypatch):
    real = FakePublisher.publish
    calls = []

    def flaky(self, request, toks, hooks):
        calls.append(1)
        if len(calls) < 3:
            raise PublisherTransientError("503 dari platform")
        return real(self, request, toks, hooks)

    monkeypatch.setattr(FakePublisher, "publish", flaky)
    uid = _send(api, _auto("youtube")).json()["uploads"][0]["id"]
    _run_queued(rendered)
    row = _upload(rendered, uid)
    assert row["status"] == "uploaded" and row["attempts"] == 3


def test_transient_errors_give_up_after_three_attempts(api, rendered, monkeypatch):
    def down(self, request, toks, hooks):
        raise PublisherTransientError("503 dari platform")

    monkeypatch.setattr(FakePublisher, "publish", down)
    uid = _send(api, _auto("tiktok")).json()["uploads"][0]["id"]
    _run_queued(rendered)
    row = _upload(rendered, uid)
    assert row["status"] == "failed" and row["attempts"] == 3
    assert row["error_message"] == "Gagal mengunggah ke TikTok setelah 3 percobaan."


def test_request_carries_layout_preset_and_visibility(api, rendered, monkeypatch):
    real = FakePublisher.publish
    seen = []

    def spy(self, request, toks, hooks):
        seen.append((request.layout_preset, request.visibility))
        return real(self, request, toks, hooks)

    monkeypatch.setattr(FakePublisher, "publish", spy)
    _send(api, _auto("youtube", visibility="unlisted"))
    _run_queued(rendered)
    assert seen == [("gaming", "unlisted")]


def test_retry_attempt_gets_publish_state_of_previous_attempt(api, rendered, monkeypatch):
    real = FakePublisher.publish
    seen = []

    def flaky(self, request, toks, hooks):
        seen.append((request.platform_publish_id, request.resumable_session_url))
        if len(seen) == 1:
            hooks.save_state(platform_publish_id="pub-1", resumable_session_url="https://unggah/1")
            raise PublisherTransientError("respons hilang")
        return real(self, request, toks, hooks)

    monkeypatch.setattr(FakePublisher, "publish", flaky)
    _send(api, _auto("tiktok"))
    _run_queued(rendered)
    assert seen == [(None, None), ("pub-1", "https://unggah/1")]


def test_retry_upload_carries_old_publish_id(api, rendered, monkeypatch):
    """Unggahan gagal mungkin sudah terkirim: adapter mengecek publish_id lama sebelum memposting."""
    real = FakePublisher.publish
    seen = []

    def sent_then_lost(self, request, toks, hooks):
        seen.append(request.platform_publish_id)
        if len(seen) == 1:
            hooks.save_state(platform_publish_id="pub-1")
            raise PublisherError("Video sudah terkirim.")
        return real(self, request, toks, hooks)

    monkeypatch.setattr(FakePublisher, "publish", sent_then_lost)
    uid = _send(api, _auto("tiktok")).json()["uploads"][0]["id"]
    _run_queued(rendered)
    assert api.post(f"/api/v1/uploads/{uid}/retry").status_code == 201
    _run_queued(rendered)
    assert seen == [None, "pub-1"]


def _fail_after_session(monkeypatch):
    real = FakePublisher.publish
    seen = []

    def publish(self, request, toks, hooks):
        seen.append((request.platform_publish_id, request.resumable_session_url))
        if len(seen) == 1:
            hooks.save_state(platform_publish_id="pub-1", resumable_session_url="https://sesi/1")
            raise PublisherError("Koneksi putus.")
        return real(self, request, toks, hooks)

    monkeypatch.setattr(FakePublisher, "publish", publish)
    return seen


def test_retry_upload_takes_over_upload_session(api, rendered, monkeypatch):
    """Byte terakhir mungkin sudah diterima: sesi lama harus bisa ditanya agar tidak posting dobel."""
    seen = _fail_after_session(monkeypatch)
    uid = _send(api, _auto("youtube")).json()["uploads"][0]["id"]
    _run_queued(rendered)
    assert _upload(rendered, uid)["resumable_session_url"] == "https://sesi/1"
    new_id = api.post(f"/api/v1/uploads/{uid}/retry").json()["id"]
    assert _upload(rendered, uid)["resumable_session_url"] is None
    _run_queued(rendered)
    assert seen == [(None, None), ("pub-1", "https://sesi/1")]
    assert _upload(rendered, new_id)["resumable_session_url"] is None


def test_retry_upload_ignores_session_of_other_file(api, rendered, monkeypatch):
    """Klip dirender ulang: sesi lama berisi video lama, jadi mulai dari awal."""
    seen = _fail_after_session(monkeypatch)
    uid = _send(api, _auto("youtube")).json()["uploads"][0]["id"]
    _run_queued(rendered)
    with rendered.begin() as conn:
        conn.execute(text("UPDATE clips SET rendered_at = '2999-01-01T00:00:00Z'"))
    assert api.post(f"/api/v1/uploads/{uid}/retry").status_code == 201
    _run_queued(rendered)
    assert seen == [(None, None), (None, None)]


@respx.mock(assert_all_called=False)
def test_youtube_outage_after_last_byte_then_retry_makes_one_video(respx_mock, api, rendered, monkeypatch):
    """Koneksi putus setelah byte terakhir diterima sampai 3 percobaan habis, lalu Coba lagi."""
    tokens.save_tokens("klipin/youtube/UC1", {"refresh_token": "r"})
    youtube.reset_cache()
    real = registry.get_publisher
    monkeypatch.setattr(registry, "get_publisher", lambda platform, cfg=None: (
        youtube.YouTubePublisher("id", "rahasia") if platform == "youtube" else real(platform, cfg)))
    respx_mock.post(youtube.TOKEN_URL).mock(
        return_value=httpx.Response(200, json={"access_token": "a", "expires_in": 3600}))
    start = respx_mock.post(url__startswith=youtube.INSERT_URL).mock(
        return_value=httpx.Response(200, headers={"Location": "https://sesi.test/1"}))
    session = respx_mock.put("https://sesi.test/1").mock(side_effect=httpx.ReadTimeout("putus"))

    uid = _send(api, _auto("youtube")).json()["uploads"][0]["id"]
    _run_queued(rendered)
    assert _upload(rendered, uid)["error_message"] == "Gagal mengunggah ke YouTube setelah 3 percobaan."

    session.mock(side_effect=None, return_value=httpx.Response(
        200, json={"id": "vid1", "status": {"privacyStatus": "private"}}))
    new_id = api.post(f"/api/v1/uploads/{uid}/retry").json()["id"]
    _run_queued(rendered)
    assert _upload(rendered, new_id)["external_url"] == "https://youtu.be/vid1"
    assert start.call_count == 1


def test_switch_manual_drops_upload_session(api, rendered, monkeypatch):
    _fail_after_session(monkeypatch)
    uid = _send(api, _auto("youtube")).json()["uploads"][0]["id"]
    _run_queued(rendered)
    assert api.post(f"/api/v1/uploads/{uid}/switch-manual").status_code == 201
    assert _upload(rendered, uid)["resumable_session_url"] is None


def test_clip_cannot_be_rerendered_while_uploading(api, rendered):
    """Windows menolak mengganti berkas yang sedang dibaca unggahan."""
    up = _send(api, _auto("youtube")).json()["uploads"][0]
    with rendered.begin() as conn:
        conn.execute(text("UPDATE clips SET status = 'approved' WHERE id = 1"))
    res = api.post("/api/v1/clips/1/render")
    assert res.status_code == 409
    assert res.json()["error"]["message"] == "Klip sedang diunggah. Tunggu selesai atau batalkan dulu."
    bulk = api.post("/api/v1/streams/1/clips/render-approved").json()
    assert bulk["jobs"] == [] and bulk["skipped"] == [{"clip_id": 1, "reason": "UPLOADING"}]

    assert api.post(f"/api/v1/jobs/{up['job']['id']}/cancel").status_code == 200
    assert api.post("/api/v1/clips/1/render").status_code == 202


def test_cancel_after_file_was_sent_keeps_warning(api, rendered, monkeypatch):
    def sent(self, request, toks, hooks):
        with rendered.connect() as conn:
            job_id = conn.execute(text("SELECT id FROM jobs WHERE status = 'running'")).scalar()
        assert api.post(f"/api/v1/jobs/{job_id}/cancel").status_code == 200
        running.cancel_event.set()
        raise PublisherError("Video sudah terkirim.")

    monkeypatch.setattr(FakePublisher, "publish", sent)
    uid = _send(api, _auto("tiktok")).json()["uploads"][0]["id"]
    running = loop.claim(rendered, heavy=False)
    loop.run_job(running)
    row = _upload(rendered, uid)
    assert row["status"] == "failed" and row["error_message"] == "Video sudah terkirim."


def test_known_post_id_is_not_posted_twice(api, rendered, monkeypatch):
    def boom(self, request, toks, hooks):
        raise AssertionError("tidak boleh memposting ulang")

    monkeypatch.setattr(FakePublisher, "publish", boom)
    uid = _send(api, _auto("tiktok")).json()["uploads"][0]["id"]
    with rendered.begin() as conn:
        conn.execute(text("UPDATE uploads SET external_post_id = 'tt-99' WHERE id = :id"), {"id": uid})
    _run_queued(rendered)
    row = _upload(rendered, uid)
    assert row["status"] == "uploaded" and row["external_post_id"] == "tt-99"


def test_retry_and_switch_manual_keep_failed_history(api, rendered):
    first = _send(api, _auto("youtube", caption="a [fake-gagal]"),
                  _auto("tiktok", caption="b [fake-gagal]")).json()["uploads"]
    _run_queued(rendered)
    yt_id, tt_id = first[0]["id"], first[1]["id"]
    by_p = {p["platform"]: p for p in api.get("/api/v1/clips/1/upload-dialog").json()["platforms"]}
    assert by_p["youtube"]["existing_upload"] is None
    assert by_p["youtube"]["failed_upload"]["id"] == yt_id
    assert by_p["youtube"]["failed_upload"]["error_message"] == "Unggahan ditolak platform (palsu)."
    assert by_p["instagram"]["failed_upload"] is None

    retried = api.post(f"/api/v1/uploads/{yt_id}/retry")
    assert retried.status_code == 201, retried.text
    body = retried.json()
    assert body["mode"] == "auto" and body["status"] == "pending" and body["job"]["id"]
    assert body["caption"] == "a [fake-gagal]" and body["title"] == "Judul YT"

    manual = api.post(f"/api/v1/uploads/{tt_id}/switch-manual")
    assert manual.status_code == 201
    assert manual.json()["mode"] == "manual" and manual.json()["package"]["caption_full"]

    assert _upload(rendered, yt_id)["status"] == "failed"
    assert _upload(rendered, tt_id)["status"] == "failed"
    by_p = {p["platform"]: p for p in api.get("/api/v1/clips/1/upload-dialog").json()["platforms"]}
    assert by_p["youtube"]["existing_upload"]["id"] == body["id"]
    assert by_p["youtube"]["failed_upload"] is None
    again = api.post(f"/api/v1/uploads/{manual.json()['id']}/retry")
    assert again.status_code == 409 and again.json()["error"]["code"] == "INVALID_STATE"
    assert api.post(f"/api/v1/uploads/{body['id']}/switch-manual").status_code == 409


def test_cancelling_upload_job_fails_the_upload(api, rendered):
    up = _send(api, _auto("tiktok")).json()["uploads"][0]
    assert api.post(f"/api/v1/jobs/{up['job']['id']}/cancel").status_code == 200
    row = _upload(rendered, up["id"])
    assert row["status"] == "failed" and row["error_message"] == "Job dibatalkan."
    retry_job = api.post(f"/api/v1/jobs/{up['job']['id']}/retry")
    assert retry_job.status_code == 409
    assert retry_job.json()["error"]["message"] == "Coba lagi dari dialog unggah Klip."


@pytest.fixture
def two_channels(rendered):
    """Akun 1 (bawaan) dan akun 3, keduanya YouTube."""
    with rendered.begin() as conn:
        conn.execute(text("UPDATE upload_accounts SET is_default = 1 WHERE id = 1"))
        conn.execute(text(
            "INSERT INTO upload_accounts (id, platform, external_account_id, display_name, keyring_ref, "
            "scopes) VALUES (3, 'youtube', 'UC3', 'Kanal Kedua', 'klipin/youtube/UC3', 's')"))
    tokens.save_tokens("klipin/youtube/UC3", {"access_token": "tok-kedua"})
    return rendered


def _posting_tokens(monkeypatch) -> list[str]:
    real, seen = FakePublisher.publish, []

    def publish(self, request, store, hooks):
        seen.append(store.load()["access_token"])
        return real(self, request, store, hooks)

    monkeypatch.setattr(FakePublisher, "publish", publish)
    return seen


def test_dialog_lists_accounts_with_own_limits(api, two_channels):
    with two_channels.begin() as conn:
        conn.execute(text("UPDATE upload_accounts SET account_status = 'needs_reauth' WHERE id = 3"))
    yt = api.get("/api/v1/clips/1/upload-dialog").json()["platforms"][0]
    assert [(a["id"], a["display_name"], a["is_default"], a["auto_available"], a["auto_blockers"])
            for a in yt["accounts"]] == [
        (1, "Akun youtube", True, True, []),
        (3, "Kanal Kedua", False, False, ["ACCOUNT_NEEDS_REAUTH"])]
    assert yt["accounts"][0]["visibility_options"] == ["private", "unlisted", "public"]
    assert yt["auto_available"] is True  # mengikuti akun bawaan


def test_upload_goes_to_chosen_account(api, two_channels, monkeypatch):
    seen = _posting_tokens(monkeypatch)
    res = _send(api, _auto("youtube", upload_account_id=3))
    assert res.status_code == 201, res.text
    assert res.json()["uploads"][0]["account_name"] == "Kanal Kedua"
    _run_queued(two_channels)
    assert seen == ["tok-kedua"]


def test_upload_without_choice_goes_to_default_account(api, two_channels, monkeypatch):
    seen = _posting_tokens(monkeypatch)
    with two_channels.begin() as conn:
        conn.execute(text("UPDATE upload_accounts SET is_default = 0"))
        conn.execute(text("UPDATE upload_accounts SET is_default = 1 WHERE id = 3"))
    assert _send(api, _auto("youtube")).status_code == 201
    _run_queued(two_channels)
    assert seen == ["tok-kedua"]


@pytest.mark.parametrize("account_id", [2, 99])  # 2 milik TikTok
def test_unknown_account_rejected(api, two_channels, account_id):
    res = _send(api, _auto("youtube", upload_account_id=account_id))
    assert res.status_code == 400
    assert list(res.json()["error"]["fields"]) == ["items[0].upload_account_id"]


def test_same_clip_stays_one_upload_per_platform(api, two_channels):
    """BR-009 per platform, walau akunnya beda."""
    assert _send(api, _auto("youtube")).status_code == 201
    res = _send(api, _auto("youtube", upload_account_id=3))
    assert res.status_code == 409 and res.json()["error"]["code"] == "DUPLICATE_UPLOAD"


def test_retry_returns_to_the_same_account(api, two_channels, monkeypatch):
    seen = _fail_after_session(monkeypatch)
    uid = _send(api, _auto("youtube", upload_account_id=3)).json()["uploads"][0]["id"]
    _run_queued(two_channels)
    retried = api.post(f"/api/v1/uploads/{uid}/retry")
    assert retried.status_code == 201 and retried.json()["account_name"] == "Kanal Kedua"
    _run_queued(two_channels)
    assert seen == [(None, None), ("pub-1", "https://sesi/1")]


def test_retry_refused_when_account_was_disconnected(api, two_channels, monkeypatch):
    _fail_after_session(monkeypatch)
    uid = _send(api, _auto("youtube", upload_account_id=3)).json()["uploads"][0]["id"]
    _run_queued(two_channels)
    assert api.delete("/api/v1/upload-accounts/3").status_code == 200
    res = api.post(f"/api/v1/uploads/{uid}/retry")
    assert res.status_code == 409 and res.json()["error"]["code"] == "AUTO_NOT_AVAILABLE"
    assert "Kanal Kedua" in res.json()["error"]["message"]
