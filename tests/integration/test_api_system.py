"""T-020 / T-048: GET /system/health, POST /system/update-ytdlp, POST /system/open-folder (TC-066)."""

import subprocess
import sys

import pytest
from sqlalchemy import text

from klipin import system
from klipin.config import get_config


def test_health_lists_checks_without_port(api, home):
    body = api.get("/api/v1/system/health").json()
    names = [c["name"] for c in body["checks"]]
    assert {"Python", "FFmpeg libass", "yt-dlp", "SQLite", "Keyring", "Ruang disk"} <= set(names)
    assert not any(n.startswith("Port") for n in names)
    assert body["ok"] == all(c["ok"] for c in body["checks"])
    assert body["backup_dir"] == str(home / "backups")


def test_update_ytdlp_fake_mode_does_nothing(api, monkeypatch):
    monkeypatch.setattr(subprocess, "run", lambda *a, **k: pytest.fail("tidak boleh dipanggil"))
    body = api.post("/api/v1/system/update-ytdlp").json()
    assert body["updated"] is False
    assert body["version_before"] == body["version_after"]


@pytest.fixture
def real_mode(monkeypatch):
    monkeypatch.setenv("KLIPIN_PROVIDERS", "real")
    get_config.cache_clear()
    monkeypatch.setattr(system.shutil, "which", lambda name: "uv")


def test_update_ytdlp_runs_lock_then_sync(api, real_mode, monkeypatch):
    calls = []
    versions = iter(["2026.10.26", "2026.11.15"])
    monkeypatch.setattr(system, "ytdlp_version", lambda: next(versions))
    monkeypatch.setattr(system.subprocess, "run", lambda args, **kw: calls.append(args) or
                        subprocess.CompletedProcess(args, 0, "", ""))
    body = api.post("/api/v1/system/update-ytdlp").json()
    assert calls == [["uv", "lock", "--upgrade-package", "yt-dlp"],
                     ["uv", "sync", "--no-install-project", "--inexact"]]
    assert body["updated"] is True
    assert body["message"] == "yt-dlp diperbarui ke 2026.11.15. Mulai ulang Klipin agar versi baru dipakai."


def test_update_ytdlp_failure_is_502(api, real_mode, monkeypatch):
    monkeypatch.setattr(system.subprocess, "run", lambda args, **kw:
                        subprocess.CompletedProcess(args, 1, "", "network unreachable"))
    resp = api.post("/api/v1/system/update-ytdlp")
    assert resp.status_code == 502
    assert resp.json()["error"]["code"] == "UPSTREAM_ERROR"
    assert "network unreachable" not in resp.text  # detail teknis hanya di log


def test_file_manager_command_per_os(tmp_path):
    target_file = tmp_path / "out" / "klip.mp4"
    target_dir = target_file.parent
    win_file = system.file_manager_command(target_file, select_file=True, platform="win32")
    assert win_file == ["explorer.exe", f"/select,{target_file.resolve()}"]
    assert system.file_manager_command(target_dir, select_file=False, platform="win32") == [
        "explorer.exe",
        str(target_dir.resolve()),
    ]
    assert system.file_manager_command(target_file, select_file=True, platform="darwin") == [
        "open",
        "-R",
        str(target_file.resolve()),
    ]
    assert system.file_manager_command(target_dir, select_file=False, platform="darwin") == [
        "open",
        str(target_dir.resolve()),
    ]
    assert system.file_manager_command(target_file, select_file=True, platform="linux") == [
        "xdg-open",
        str(target_dir.resolve()),
    ]


def test_tc066_open_folder_for_rendered_and_unrendered_clip(api, engine, home, monkeypatch):
    out_dir = home / "output"
    out_dir.mkdir(parents=True, exist_ok=True)
    rendered_file = out_dir / "hasil.mp4"
    rendered_file.write_bytes(b"mp4-dummy")

    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO source_streams (id, source_type, platform, source_url, title, status) "
                "VALUES (1, 'vod_url', 'youtube', 'https://youtu.be/uji', 'Stream Uji', 'ready')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO clips (id, source_stream_id, origin, status, start_ms, end_ms, "
                "layout_preset_id, subtitle_style_id, output_video_path, render_manifest) VALUES "
                "(1, 1, 'auto', 'rendered', 0, 20000, 1, 1, :mp4, :rm), "
                "(2, 1, 'auto', 'approved', 0, 20000, 1, 1, NULL, NULL)"
            ),
            {"mp4": str(rendered_file), "rm": '{"manifest_version":1}'},
        )

    # Klip belum dirender & ID tidak ada ditolak 404; payload tanpa clip_id ditolak 400
    assert api.post("/api/v1/system/open-folder", json={"target": "clip", "clip_id": 2}).status_code == 404
    assert api.post("/api/v1/system/open-folder", json={"target": "clip", "clip_id": 999}).status_code == 404
    bad = api.post("/api/v1/system/open-folder", json={"target": "clip"})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "VALIDATION_ERROR"

    # Dalam mode fake, open-folder tetap 200 tanpa memunculkan proses file manager OS
    monkeypatch.setattr(subprocess, "Popen", lambda *a, **k: pytest.fail("Popen tidak boleh dipanggil di mode fake"))
    assert api.post("/api/v1/system/open-folder", json={"target": "clip", "clip_id": 1}).json() == {"opened": True}

    # Dalam mode real, perintah OS dipanggil lewat _spawn_file_manager
    monkeypatch.setenv("KLIPIN_PROVIDERS", "real")
    get_config.cache_clear()
    calls: list[list[str]] = []
    monkeypatch.setattr(system, "_spawn_file_manager", calls.append)

    r_clip = api.post("/api/v1/system/open-folder", json={"target": "clip", "clip_id": 1})
    assert r_clip.status_code == 200 and r_clip.json() == {"opened": True}
    # xdg-open di Linux tidak bisa menyorot file, jadi yang dibuka foldernya
    opened = rendered_file if sys.platform in ("win32", "darwin") else out_dir
    assert len(calls) == 1 and calls[0][-1].endswith(str(opened.resolve()))

    r_out = api.post("/api/v1/system/open-folder", json={"target": "output"})
    assert r_out.status_code == 200 and r_out.json() == {"opened": True}
    assert len(calls) == 2 and calls[1][-1] == str(out_dir.resolve())

    # Target stream: 404 jika folder stream belum ada, 200 setelah ada
    assert api.post("/api/v1/system/open-folder", json={"target": "stream", "stream_id": 1}).status_code == 404
    stream_dir = home / "streams" / "1"
    stream_dir.mkdir(parents=True)
    r_stream = api.post("/api/v1/system/open-folder", json={"target": "stream", "stream_id": 1})
    assert r_stream.status_code == 200 and r_stream.json() == {"opened": True}
    assert len(calls) == 3 and calls[2][-1] == str(stream_dir.resolve())


def test_cookies_lifecycle(api, home):
    # Awalnya belum ada
    init = api.get("/api/v1/system/cookies")
    assert init.status_code == 200
    assert init.json() == {"present": False, "size_bytes": None, "updated_at": None}

    # Kosong & format bukan Netscape ditolak 400 VALIDATION_ERROR
    empty_resp = api.put("/api/v1/system/cookies", json={"content": "   \n"})
    assert empty_resp.status_code == 400
    assert empty_resp.json()["error"]["code"] == "VALIDATION_ERROR"

    invalid_resp = api.put("/api/v1/system/cookies", json={"content": "bukan format cookie netscape"})
    assert invalid_resp.status_code == 400
    assert invalid_resp.json()["error"]["code"] == "VALIDATION_ERROR"
    assert not (home / "cookies.txt").exists()

    # Format Netscape valid (termasuk baris #HttpOnly_) tersimpan tanpa membocorkan nilai cookie
    secret_val = "RAHASIA_COOKIE_TOKEN_12345"
    netscape = (
        "# Netscape HTTP Cookie File\n"
        f"#HttpOnly_.youtube.com\tTRUE\t/\tTRUE\t2147483647\t__Secure-1PSID\t{secret_val}\n"
    )
    put_resp = api.put("/api/v1/system/cookies", json={"content": netscape})
    assert put_resp.status_code == 200
    body = put_resp.json()
    assert body["present"] is True
    assert body["size_bytes"] > 0
    assert body["updated_at"] is not None
    assert secret_val not in put_resp.text
    assert (home / "cookies.txt").read_text(encoding="utf-8") == netscape

    # GET ulang mengembalikan status terpasang tanpa isi cookie
    get_resp = api.get("/api/v1/system/cookies")
    assert get_resp.status_code == 200
    assert get_resp.json()["present"] is True
    assert secret_val not in get_resp.text

    # DELETE menghapus file dari disk
    del_resp = api.delete("/api/v1/system/cookies")
    assert del_resp.status_code == 200
    assert del_resp.json() == {"present": False, "size_bytes": None, "updated_at": None}
    assert not (home / "cookies.txt").exists()


def test_usage_sums_transcribed_audio_of_last_30_days(api, engine):
    assert api.get("/api/v1/system/usage").json() == {"days": 30, "transcribed_ms": 0}
    recent, old = "strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-29 days')", "strftime('%Y-%m-%dT%H:%M:%SZ', 'now', '-31 days')"
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO source_streams (id, source_type, platform, source_url, title, status) "
                          "VALUES (1, 'vod_url', 'youtube', 'https://youtu.be/x', 'Stream', 'ready')"))
        for i, (start, end, status, created) in enumerate([
            (0, 600_000, "done", recent), (600_000, 690_000, "done", recent),
            (700_000, 800_000, "pending", recent), (900_000, 990_000, "done", old),
        ]):
            conn.execute(text(
                "INSERT INTO transcription_chunks (source_stream_id, chunk_index, start_ms, end_ms, status, created_at) "
                f"VALUES (1, :i, :a, :b, :st, {created})"), {"i": i, "a": start, "b": end, "st": status})
    assert api.get("/api/v1/system/usage").json() == {"days": 30, "transcribed_ms": 690_000}
