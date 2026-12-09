"""T-049: dialog unggah, Paket Unggah manual, mark-posted, dan hapus unggahan (TC-049–TC-055)."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from klipin.config import get_config


@pytest.fixture
def setup_rendered(engine, home):
    out_dir = home / "output"
    out_dir.mkdir(parents=True, exist_ok=True)
    mp4 = out_dir / "2026-11-22_namastreamer_jumpscare-brutal.mp4"
    srt = out_dir / "2026-11-22_namastreamer_jumpscare-brutal.srt"
    mp4.write_bytes(b"mp4-rendered-bytes")
    srt.write_text("1\n00:00:00,000 --> 00:00:02,000\nhalo\n", encoding="utf-8")

    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO channels (id, platform, external_id, name) "
                "VALUES (4, 'youtube', 'UC1', 'NamaStreamer')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO source_streams (id, channel_id, source_type, platform, source_url, "
                "title, status, duration_ms, detected_language) "
                "VALUES (1, 4, 'vod_url', 'youtube', 'https://youtu.be/x', 'Stream Horor', 'ready', 90000, 'id')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO clips (id, source_stream_id, origin, status, start_ms, end_ms, "
                "layout_preset_id, subtitle_style_id, title, output_video_path, output_srt_path, "
                "rendered_at, render_manifest) "
                "VALUES "
                "(1, 1, 'auto', 'rendered', 0, 30000, 1, 2, 'Jumpscare Brutal', :mp4, :srt, "
                "'2026-11-22T00:00:00Z', :rm), "
                "(2, 1, 'auto', 'approved', 30000, 60000, 1, 2, 'Klip Disetujui', NULL, NULL, NULL, NULL), "
                "(3, 1, 'auto', 'candidate', 60000, 85000, 1, 2, 'Klip Kandidat', NULL, NULL, NULL, NULL)"
            ),
            {"mp4": str(mp4), "srt": str(srt), "rm": '{"manifest_version":1}'},
        )
    return engine, mp4, srt


def test_tc049_manual_upload_package_and_upload_dialog(api, setup_rendered, home, monkeypatch):
    _, mp4, _ = setup_rendered
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_ID", "client-id")
    monkeypatch.setenv("GOOGLE_OAUTH_CLIENT_SECRET", "client-secret")
    get_config.cache_clear()

    dlg = api.get("/api/v1/clips/1/upload-dialog")
    assert dlg.status_code == 200
    body = dlg.json()
    assert body["clip"]["id"] == 1
    assert body["clip"]["file_bytes"] == mp4.stat().st_size
    assert body["default_mode"] == "manual"
    by_p = {p["platform"]: p for p in body["platforms"]}
    assert set(by_p) == {"youtube", "tiktok", "instagram", "facebook"}
    assert by_p["youtube"]["auto_available"] is False
    assert by_p["youtube"]["auto_blockers"] == ["ACCOUNT_NOT_CONNECTED"]
    assert by_p["tiktok"]["auto_blockers"] == ["PLATFORM_NOT_CONFIGURED"]
    assert body["caption_drafts"]["youtube"]["title"] == "Jumpscare Brutal"
    assert body["manual_upload_urls"]["tiktok"] == "https://www.tiktok.com/upload"
    assert body["caption_templates"] == {"youtube": "", "tiktok": "", "instagram": "", "facebook": ""}

    # Template caption per platform ikut digabungkan di package.caption_full
    patch_res = api.patch(
        "/api/v1/settings",
        json={"caption_templates": {"youtube": "", "tiktok": "Klip dari {kanal}", "instagram": "", "facebook": ""}},
    )
    assert patch_res.status_code == 200
    assert api.get("/api/v1/clips/1/upload-dialog").json()["caption_templates"]["tiktok"] == "Klip dari NamaStreamer"

    res = api.post(
        "/api/v1/clips/1/uploads",
        json={
            "items": [
                {"platform": "tiktok", "mode": "manual", "caption": "POV jumpscare", "hashtags": ["#fyp", "#horor"]},
                {"platform": "instagram", "mode": "manual", "caption": "Reels horor", "hashtags": ["#reels"]},
            ]
        },
    )
    assert res.status_code == 201
    uploads = res.json()["uploads"]
    assert len(uploads) == 2
    assert [(u["platform"], u["mode"], u["status"]) for u in uploads] == [
        ("tiktok", "manual", "pending"),
        ("instagram", "manual", "pending"),
    ]
    tt_pkg = uploads[0]["package"]
    assert tt_pkg["video_url"] == "/api/v1/media/clips/1/video?download=1"
    assert tt_pkg["srt_url"] == "/api/v1/media/clips/1/srt"
    assert tt_pkg["caption_full"] == "POV jumpscare\n\n#fyp #horor\n\nKlip dari NamaStreamer"
    assert tt_pkg["upload_page_url"] == "https://www.tiktok.com/upload"
    assert tt_pkg["output_folder"] == str(home / "output")

    listed = api.get("/api/v1/clips/1/uploads")
    assert listed.status_code == 200
    assert len(listed.json()["uploads"]) == 2
    assert listed.json()["uploads"][0]["package"]["caption_full"] == tt_pkg["caption_full"]


def test_tc050_upload_before_render_rejected(api, setup_rendered):
    for clip_id in (2, 3):
        dlg = api.get(f"/api/v1/clips/{clip_id}/upload-dialog")
        assert dlg.status_code == 409
        assert dlg.json()["error"] == {"code": "INVALID_STATE", "message": "Render klip dulu."}

        crt = api.post(
            f"/api/v1/clips/{clip_id}/uploads",
            json={"items": [{"platform": "tiktok", "mode": "manual", "caption": "tes", "hashtags": []}]},
        )
        assert crt.status_code == 409
        assert crt.json()["error"] == {"code": "INVALID_STATE", "message": "Render klip dulu."}


def test_tc051_duplicate_upload_per_platform_rejected_and_db_unique_index(api, setup_rendered):
    db, _, _ = setup_rendered
    first = api.post(
        "/api/v1/clips/1/uploads",
        json={"items": [{"platform": "tiktok", "mode": "manual", "caption": "a", "hashtags": []}]},
    )
    assert first.status_code == 201

    dup_manual = api.post(
        "/api/v1/clips/1/uploads",
        json={"items": [{"platform": "tiktok", "mode": "manual", "caption": "b", "hashtags": []}]},
    )
    assert dup_manual.status_code == 409
    assert dup_manual.json()["error"]["code"] == "DUPLICATE_UPLOAD"

    dup_auto = api.post(
        "/api/v1/clips/1/uploads",
        json={"items": [{"platform": "tiktok", "mode": "auto", "caption": "c", "hashtags": []}]},
    )
    assert dup_auto.status_code == 409
    assert dup_auto.json()["error"]["code"] == "DUPLICATE_UPLOAD"

    with pytest.raises(IntegrityError), db.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO uploads (clip_id, platform, mode, status) "
                "VALUES (1, 'tiktok', 'manual', 'pending')"
            )
        )


def test_tc052_auto_without_account_rejected_all_or_nothing(api, setup_rendered):
    db, _, _ = setup_rendered
    auto_err = api.post(
        "/api/v1/clips/1/uploads",
        json={
            "items": [
                {"platform": "instagram", "mode": "manual", "caption": "ok", "hashtags": ["#a"]},
                {"platform": "youtube", "mode": "auto", "title": "Judul YT", "caption": "ok", "hashtags": ["#shorts"]},
            ]
        },
    )
    assert auto_err.status_code == 409
    assert auto_err.json()["error"]["code"] == "AUTO_NOT_AVAILABLE"
    with db.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM uploads WHERE clip_id = 1")).scalar() == 0

    bad_val = api.post(
        "/api/v1/clips/1/uploads",
        json={
            "items": [
                {"platform": "instagram", "mode": "manual", "caption": "ok", "hashtags": ["#a"]},
                {"platform": "youtube", "mode": "manual", "title": "", "caption": "ok", "hashtags": ["tanpahash"]},
            ]
        },
    )
    assert bad_val.status_code == 400
    err = bad_val.json()["error"]
    assert err["code"] == "VALIDATION_ERROR"
    assert "items[1].title" in err["fields"] and "items[1].hashtags" in err["fields"]
    with db.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM uploads WHERE clip_id = 1")).scalar() == 0


def test_tc053_mark_posted_saves_url_and_updates_clip_badges(api, setup_rendered):
    crt = api.post(
        "/api/v1/clips/1/uploads",
        json={
            "items": [
                {"platform": "tiktok", "mode": "manual", "caption": "a", "hashtags": []},
                {"platform": "instagram", "mode": "manual", "caption": "b", "hashtags": []},
            ]
        },
    )
    tt_id = crt.json()["uploads"][0]["id"]
    ig_id = crt.json()["uploads"][1]["id"]

    url = "https://www.tiktok.com/@akun/video/7311111111111111111"
    ok = api.post(f"/api/v1/uploads/{tt_id}/mark-posted", json={"external_url": url})
    assert ok.status_code == 200
    assert ok.json()["status"] == "uploaded"
    assert ok.json()["external_url"] == url
    assert ok.json()["uploaded_at"] is not None

    # Idempoten saat dipanggil ulang pada status uploaded
    again = api.post(f"/api/v1/uploads/{tt_id}/mark-posted", json={"external_url": url})
    assert again.status_code == 200 and again.json()["status"] == "uploaded"

    # URL kosong tetap diperbolehkan (FR-026)
    ig_ok = api.post(f"/api/v1/uploads/{ig_id}/mark-posted", json={"external_url": None})
    assert ig_ok.status_code == 200
    assert ig_ok.json()["status"] == "uploaded" and ig_ok.json()["external_url"] is None

    clips_list = api.get("/api/v1/streams/1/clips").json()["items"]
    clip1 = next(c for c in clips_list if c["id"] == 1)
    assert clip1["uploads"] == [
        {"platform": "tiktok", "mode": "manual", "status": "uploaded"},
        {"platform": "instagram", "mode": "manual", "status": "uploaded"},
    ]


def test_tc054_mark_posted_rejects_wrong_platform_domain(api, setup_rendered):
    crt = api.post(
        "/api/v1/clips/1/uploads",
        json={"items": [{"platform": "tiktok", "mode": "manual", "caption": "a", "hashtags": []}]},
    )
    tt_id = crt.json()["uploads"][0]["id"]

    for bad_url in (
        "https://www.youtube.com/watch?v=123",
        "http://www.tiktok.com/@akun/video/123",
    ):
        resp = api.post(f"/api/v1/uploads/{tt_id}/mark-posted", json={"external_url": bad_url})
        assert resp.status_code == 400
        assert resp.json()["error"]["code"] == "VALIDATION_ERROR"
        assert resp.json()["error"]["message"] == "URL tidak sesuai platform TikTok."

    listed = api.get("/api/v1/clips/1/uploads").json()["uploads"]
    assert listed[0]["status"] == "pending"


def test_tc055_delete_pending_manual_upload_and_delete_uploaded_history_with_confirm(api, setup_rendered):
    db, _, _ = setup_rendered
    crt = api.post(
        "/api/v1/clips/1/uploads",
        json={"items": [{"platform": "tiktok", "mode": "manual", "caption": "a", "hashtags": []}]},
    )
    tt_id = crt.json()["uploads"][0]["id"]

    d1 = api.delete(f"/api/v1/uploads/{tt_id}")
    assert d1.status_code == 200 and d1.json() == {"deleted": True}
    assert api.get("/api/v1/clips/1/uploads").json()["uploads"] == []

    # Bisa dibuat ulang setelah dibatalkan
    recreate = api.post(
        "/api/v1/clips/1/uploads",
        json={"items": [{"platform": "tiktok", "mode": "manual", "caption": "baru", "hashtags": []}]},
    )
    assert recreate.status_code == 201
    new_id = recreate.json()["uploads"][0]["id"]
    api.post(f"/api/v1/uploads/{new_id}/mark-posted", json={})

    # Hapus riwayat uploaded wajib ?confirm=true
    need_confirm = api.delete(f"/api/v1/uploads/{new_id}")
    assert need_confirm.status_code == 400
    deleted_ok = api.delete(f"/api/v1/uploads/{new_id}?confirm=true")
    assert deleted_ok.status_code == 200 and deleted_ok.json() == {"deleted": True}
    assert api.get("/api/v1/clips/1/uploads").json()["uploads"] == []

    # Unggahan auto pending ditolak 409 sebelum Job dibatalkan
    with db.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO upload_accounts (id, platform, external_account_id, display_name, keyring_ref, scopes) "
                "VALUES (1, 'tiktok', 'tt1', 'AkunTT', 'klipin/tiktok/tt1', 'video.publish')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO uploads (id, clip_id, platform, mode, upload_account_id, status) "
                "VALUES (99, 1, 'tiktok', 'auto', 1, 'pending')"
            )
        )
    auto_del = api.delete("/api/v1/uploads/99")
    assert auto_del.status_code == 409 and auto_del.json()["error"]["code"] == "INVALID_STATE"


def test_list_all_uploads_read_only_newest_first(api, setup_rendered):
    """Keputusan #85: GET /uploads untuk Ringkasan; filter status, validasi, tanpa menulis."""
    assert api.get("/api/v1/uploads").json() == {"items": [], "total": 0}
    created = api.post("/api/v1/clips/1/uploads", json={"items": [
        {"platform": "tiktok", "mode": "manual", "caption": "a", "hashtags": []},
        {"platform": "youtube", "mode": "manual", "caption": "b", "hashtags": []},
    ]}).json()["uploads"]
    url = "https://www.tiktok.com/@akun/video/7311111111111111111"
    api.post(f"/api/v1/uploads/{created[0]['id']}/mark-posted", json={"external_url": url})

    body = api.get("/api/v1/uploads").json()
    assert body["total"] == 2
    assert [u["platform"] for u in body["items"]] == ["youtube", "tiktok"]
    first = body["items"][1]
    assert first["clip_title"] == "Jumpscare Brutal" and first["stream_title"] == "Stream Horor"
    assert first["source_stream_id"] == 1 and first["external_url"] == url
    assert first["uploaded_at"] is not None

    posted = api.get("/api/v1/uploads?status=uploaded").json()
    assert posted["total"] == 1 and posted["items"][0]["status"] == "uploaded"
    assert api.get("/api/v1/uploads?status=posted").status_code == 400
    assert api.get("/api/v1/uploads?limit=0").status_code in (400, 422)
