"""T-058: audit keamanan lokal otomatis menyeluruh (TC-070 s.d. TC-076, NFR-005, NFR-006)."""

import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import text

from klipin.__main__ import bind_sockets
from klipin.config import ROOT_DIR, Config
from tests.conftest import PORT, TOKEN

FRONTEND_SRC = ROOT_DIR / "frontend" / "src"
CANARY_LLM = "sk-ant-canary-secret-99887766"
CANARY_TRANSCRIBER = "dg-canary-secret-11223344"


def _unauth_client(api: TestClient) -> TestClient:
    return TestClient(
        api.app,
        base_url=f"http://127.0.0.1:{PORT}",
        raise_server_exceptions=False,
    )


def _flush_logs() -> None:
    for h in logging.getLogger().handlers:
        h.flush()


def _seed_rendered_clip(engine, home: Path) -> int:
    out_dir = home / "output"
    out_dir.mkdir(parents=True, exist_ok=True)
    mp4 = out_dir / "uji.mp4"
    mp4.write_bytes(b"mp4-dummy")
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO channels (id, platform, external_id, name) VALUES (1, 'youtube', 'UCsec', 'KanalSec')")
        )
        conn.execute(
            text(
                "INSERT INTO source_streams (id, channel_id, source_type, platform, source_url, "
                "title, status, duration_ms, detected_language) "
                "VALUES (1, 1, 'vod_url', 'youtube', 'https://youtu.be/sec1', 'Stream Sec', 'ready', 60000, 'id')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO clips (id, source_stream_id, origin, status, start_ms, end_ms, "
                "layout_preset_id, subtitle_style_id, output_video_path, rendered_at, render_manifest, title) "
                "VALUES (1, 1, 'auto', 'rendered', 0, 30000, 1, 1, :out, '2026-11-22T00:00:00Z', :rm, 'Klip Sec')"
            ),
            {"out": str(mp4), "rm": '{"manifest_version":1}'},
        )
    return 1


def test_tc070_real_app_cross_origin_and_missing_token_blocked(api):
    raw = _unauth_client(api)
    post_resp = raw.post(
        "/api/v1/streams",
        headers={"Host": f"127.0.0.1:{PORT}", "Origin": "https://evil.example"},
        json={"url": "https://youtu.be/x", "mode": "vod"},
    )
    assert post_resp.status_code == 403
    assert post_resp.json()["error"]["code"] == "FORBIDDEN_ORIGIN"
    assert not any(k.lower().startswith("access-control-") for k in post_resp.headers)

    opt_resp = raw.options(
        "/api/v1/streams",
        headers={
            "Host": f"127.0.0.1:{PORT}",
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST",
        },
    )
    assert opt_resp.status_code == 403
    assert not any(k.lower().startswith("access-control-") for k in opt_resp.headers)


@pytest.mark.parametrize("bad_host", ["evil.example:8765", "192.168.1.99:8765", "127.0.0.1:9999", ""])
def test_tc071_dns_rebinding_blocked_on_root_and_api(api, bad_host):
    raw = _unauth_client(api)
    headers = {"Host": bad_host, "X-Klipin-Token": TOKEN}
    r_index = raw.get("/", headers=headers)
    r_api = raw.get("/api/v1/settings", headers=headers)
    assert r_index.status_code == 403 and TOKEN not in r_index.text
    assert r_api.status_code == 403 and r_api.json()["error"]["code"] == "FORBIDDEN_ORIGIN"


def test_tc072_config_rejects_non_loopback_and_binds_loopback_only():
    for non_loopback in ("0.0.0.0", "192.168.1.10", "::"):
        with pytest.raises(ValidationError):
            Config(klipin_host=non_loopback)

    socks = bind_sockets(["127.0.0.1", "::1"], 0)
    try:
        assert {s.getsockname()[0] for s in socks} <= {"127.0.0.1", "::1"}
    finally:
        for s in socks:
            s.close()


def test_tc073_media_traversal_and_fs_list_system_dir_safe(api, engine, tmp_path):
    _seed_rendered_clip(engine, tmp_path)
    for traversal in (
        "/api/v1/media/clips/../../klipin.db",
        "/api/v1/media/clips/%2e%2e%2f%2e%2e%2fklipin.db",
        "/api/v1/media/streams/1/segments/../../klipin.db",
    ):
        resp = api.get(traversal)
        assert resp.status_code in (400, 404)
        assert b"SQLite format 3" not in resp.content

    probe_dir = tmp_path / "sys_sim"
    probe_dir.mkdir()
    (probe_dir / ".env").write_text("SECRET_ENV=jangan_bocor", encoding="utf-8")
    (probe_dir / "klipin.db").write_bytes(b"SQLite format 3\x00rahasia")

    fs_resp = api.get("/api/v1/fs/list", params={"path": str(probe_dir)})
    assert fs_resp.status_code == 200
    assert fs_resp.json()["entries"] == []
    assert "SECRET_ENV" not in fs_resp.text
    assert "SQLite format 3" not in fs_resp.text


def test_tc074_oauth_callback_forged_state_never_creates_account(api, engine):
    raw = _unauth_client(api)
    resp = raw.get(
        "/oauth/callback/tiktok?code=x&state=palsu",
        headers={"Host": f"127.0.0.1:{PORT}"},
    )
    assert resp.status_code in (400, 404)
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM upload_accounts")).scalar() == 0


def test_tc075_no_secret_leakage_in_responses_logs_or_database(api, engine, home, memory_keyring):
    clip_id = _seed_rendered_clip(engine, home)

    r_put_llm = api.put("/api/v1/secrets/llm_api_key", json={"value": CANARY_LLM})
    r_put_tr = api.put("/api/v1/secrets/transcriber_api_key", json={"value": CANARY_TRANSCRIBER})
    assert r_put_llm.status_code == 200 and r_put_tr.status_code == 200

    responses = [
        r_put_llm.text,
        r_put_tr.text,
        api.get("/api/v1/settings").text,
        api.post("/api/v1/secrets/llm_api_key/test").text,
        api.post("/api/v1/secrets/transcriber_api_key/test").text,
        api.post(
            f"/api/v1/clips/{clip_id}/captions",
            json={"platforms": ["youtube", "tiktok"], "force": False},
        ).text,
        api.get("/api/v1/system/health").text,
        api.get("/api/v1/jobs").text,
    ]
    # Pastikan masking hanya menampilkan 4 karakter terakhir
    settings_json = api.get("/api/v1/settings").json()
    assert settings_json["secrets"]["llm_api_key"]["masked"] == "…7766"
    assert settings_json["secrets"]["transcriber_api_key"]["masked"] == "…3344"

    for payload in responses:
        assert CANARY_LLM not in payload
        assert CANARY_TRANSCRIBER not in payload

    # Uji juga kasus API key invalid yang menulis log gagal: key tetap tidak boleh bocor ke respons/log
    invalid_canary = "invalid-canary-secret-55443322"
    r_inv_put = api.put("/api/v1/secrets/transcriber_api_key", json={"value": invalid_canary})
    assert r_inv_put.status_code == 200
    r_inv_test = api.post("/api/v1/secrets/transcriber_api_key/test")
    assert r_inv_test.status_code == 200
    assert r_inv_test.json()["ok"] is False
    assert invalid_canary not in r_inv_put.text
    assert invalid_canary not in r_inv_test.text

    _flush_logs()
    log_file = home / "logs" / "klipin.log"
    if log_file.is_file():
        logs = log_file.read_text(encoding="utf-8", errors="replace")
        assert CANARY_LLM not in logs
        assert CANARY_TRANSCRIBER not in logs
        assert invalid_canary not in logs

    engine.dispose()
    for db_name in ("klipin.db", "klipin.db-wal"):
        db_file = home / db_name
        if db_file.is_file():
            raw_bytes = db_file.read_bytes()
            assert CANARY_LLM.encode("utf-8") not in raw_bytes
            assert CANARY_TRANSCRIBER.encode("utf-8") not in raw_bytes
            assert invalid_canary.encode("utf-8") not in raw_bytes


def test_tc076_sql_injection_stored_safely_and_xss_controls_enforced(api, engine, home):
    clip_id = _seed_rendered_clip(engine, home)
    sqli_xss_title = "'); DROP TABLE clips;-- <script>alert(1)</script>"

    # SQLi pada PATCH clips tersimpan aman sebagai string (parameterized query)
    r_patch = api.patch(f"/api/v1/clips/{clip_id}", json={"title": sqli_xss_title})
    assert r_patch.status_code == 200
    assert r_patch.json()["title"] == sqli_xss_title
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT id, title FROM clips")).all()
    assert rows == [(1, sqli_xss_title)]

    # Judul YouTube dengan `<` atau `>` ditolak di /captions maupun /uploads
    r_cap = api.patch(
        f"/api/v1/clips/{clip_id}/captions",
        json={"youtube": {"title": "<script>alert(1)</script>"}},
    )
    assert r_cap.status_code == 400
    assert r_cap.json()["error"]["code"] == "VALIDATION_ERROR"

    # Kembalikan status rendered (karena PATCH judul tadi memindahkannya ke approved) lalu uji /uploads
    with engine.begin() as conn:
        conn.execute(text("UPDATE clips SET status = 'rendered' WHERE id = :id"), {"id": clip_id})

    r_up = api.post(
        f"/api/v1/clips/{clip_id}/uploads",
        json={
            "items": [
                {
                    "platform": "youtube",
                    "mode": "manual",
                    "title": "Judul <script>x</script>",
                    "caption": "Halo",
                    "hashtags": ["#shorts"],
                }
            ]
        },
    )
    assert r_up.status_code == 400
    assert r_up.json()["error"]["code"] == "VALIDATION_ERROR"

    # Cek statis frontend: React escaping otomatis, tidak ada sink DOM berbahaya
    for ts_file in FRONTEND_SRC.rglob("*"):
        if ts_file.suffix in (".ts", ".tsx"):
            src = ts_file.read_text(encoding="utf-8")
            assert "dangerouslySetInnerHTML" not in src, ts_file.name
            assert ".innerHTML" not in src, ts_file.name
            assert "document.write(" not in src, ts_file.name
