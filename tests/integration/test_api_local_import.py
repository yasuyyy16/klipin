"""T-054: endpoint penjelajah file lokal `GET /fs/list` dan impor `POST /streams/local`. TC-005, TC-006, TC-073."""

import os
import shutil
import stat
from pathlib import Path

from sqlalchemy import text

from klipin import fs as fs_mod

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
VALID_MP4 = FIXTURES / "gaming_facecam_30s.mp4"
NO_AUDIO_MP4 = FIXTURES / "no_audio_10s.mp4"
CORRUPT_MP4 = FIXTURES / "corrupt.mp4"


def _q(engine, sql, **params):
    with engine.connect() as conn:
        return conn.execute(text(sql), params).all()


def test_tc005_local_mp4_valid_reference_and_copy(api, engine, home, tmp_path):
    # 1) Referensi langsung (copy_to_workdir=False)
    r1 = api.post(
        "/api/v1/streams/local",
        json={"path": str(VALID_MP4), "channel_id": None, "copy_to_workdir": False},
    )
    assert r1.status_code == 201
    b1 = r1.json()
    assert b1["stream"]["source_type"] == "local_file"
    assert b1["stream"]["platform"] == "local"
    assert b1["stream"]["status"] == "processing"
    assert abs(b1["stream"]["duration_ms"] - 30_000) <= 50
    assert b1["job"]["job_type"] == "detect_layout"
    assert [j["job_type"] for j in b1["jobs"]] == ["detect_layout", "score_highlights"]
    assert all(j["status"] == "queued" for j in b1["jobs"])

    sid1 = b1["stream"]["id"]
    row1 = _q(
        engine,
        "SELECT video_path, video_width, video_height, video_fps FROM source_streams WHERE id = :s",
        s=sid1,
    )[0]
    assert Path(row1[0]) == Path(os.path.abspath(str(VALID_MP4)))
    assert row1[1] == 960 and row1[2] == 540 and row1[3] and row1[3] > 0

    # 2) Salin ke folder kerja (copy_to_workdir=True) + Kanal
    with engine.begin() as conn:
        ch_id = conn.execute(
            text("INSERT INTO channels (platform, name) VALUES ('local', 'Rekaman OBS') RETURNING id")
        ).scalar()
    src_copy = tmp_path / "rekaman_obs.mp4"
    shutil.copy2(VALID_MP4, src_copy)

    r2 = api.post(
        "/api/v1/streams/local",
        json={"path": str(src_copy), "channel_id": ch_id, "copy_to_workdir": True},
    )
    assert r2.status_code == 201
    b2 = r2.json()
    sid2 = b2["stream"]["id"]
    assert b2["stream"]["channel_id"] == ch_id
    copied_path = Path(
        _q(engine, "SELECT video_path FROM source_streams WHERE id = :s", s=sid2)[0][0]
    )
    assert copied_path == home / "streams" / str(sid2) / "source.mp4"
    assert copied_path.is_file()
    assert copied_path.stat().st_size == src_copy.stat().st_size

    # 3) Mode transkripsi full mengantrekan detect_layout + transcribe langsung
    assert api.patch("/api/v1/settings", json={"transcribe_mode": "full"}).status_code == 200
    r3 = api.post(
        "/api/v1/streams/local",
        json={"path": str(VALID_MP4), "channel_id": None, "copy_to_workdir": False},
    )
    assert r3.status_code == 201
    assert [j["job_type"] for j in r3.json()["jobs"]] == ["detect_layout", "transcribe"]


def test_local_import_never_adopts_leftover_folder(api, home):
    (home / "streams" / "5").mkdir(parents=True)
    r = api.post("/api/v1/streams/local", json={"path": str(VALID_MP4), "channel_id": None,
                                                "copy_to_workdir": False})
    assert r.status_code == 201 and r.json()["stream"]["id"] == 6


def test_tc006_local_mp4_without_audio_rejected(api, engine):
    resp = api.post(
        "/api/v1/streams/local",
        json={"path": str(NO_AUDIO_MP4), "copy_to_workdir": False},
    )
    assert resp.status_code == 400
    err = resp.json()["error"]
    assert err["code"] == "VALIDATION_ERROR"
    assert "Video tidak memiliki audio" in err["message"]
    assert _q(engine, "SELECT count(*) FROM source_streams") == [(0,)]
    assert _q(engine, "SELECT count(*) FROM jobs") == [(0,)]


def test_local_import_validation_errors(api, engine, tmp_path, monkeypatch):
    # Path tidak ada
    r_missing = api.post(
        "/api/v1/streams/local",
        json={"path": str(tmp_path / "tidak_ada.mp4")},
    )
    assert r_missing.status_code == 400
    assert r_missing.json()["error"]["code"] == "VALIDATION_ERROR"

    # Ekstensi tidak didukung
    txt = tmp_path / "catatan.txt"
    txt.write_text("bukan video", encoding="utf-8")
    r_ext = api.post("/api/v1/streams/local", json={"path": str(txt)})
    assert r_ext.status_code == 400
    assert r_ext.json()["error"]["code"] == "VALIDATION_ERROR"

    # File rusak
    r_corrupt = api.post("/api/v1/streams/local", json={"path": str(CORRUPT_MP4)})
    assert r_corrupt.status_code == 400
    assert r_corrupt.json()["error"]["code"] == "VALIDATION_ERROR"

    # File > 20 GB
    monkeypatch.setattr(fs_mod, "MAX_LOCAL_FILE_BYTES", 1024)
    r_big = api.post("/api/v1/streams/local", json={"path": str(VALID_MP4)})
    assert r_big.status_code == 400
    assert "20 GB" in r_big.json()["error"]["message"]

    assert _q(engine, "SELECT count(*) FROM source_streams") == [(0,)]


def test_tc073_path_traversal_and_fs_list_metadata_only(api, tmp_path, monkeypatch):
    # 1) Path traversal pada endpoint media ditolak (404/400), tidak pernah mengembalikan klipin.db.
    for bad_url in (
        "/api/v1/media/clips/../../klipin.db",
        "/api/v1/media/clips/%2e%2e/%2e%2e/klipin.db",
        "/api/v1/media/streams/1/segments/../../klipin.db",
    ):
        r = api.get(bad_url)
        assert r.status_code in (400, 404)
        assert b"SQLite format 3" not in r.content

    # 2) GET /fs/list tanpa path -> daftar drive / home
    root_resp = api.get("/api/v1/fs/list")
    assert root_resp.status_code == 200
    root_body = root_resp.json()
    assert root_body["path"] == ""
    assert root_body["parent"] is None
    assert len(root_body["entries"]) >= 1
    assert all(e["type"] == "dir" for e in root_body["entries"])

    # 3) GET /fs/list ke folder berisi file sensitif + video + subfolder -> hanya folder & video, tanpa isi file
    sub = tmp_path / "rekaman"
    sub.mkdir()
    (sub / "sub_folder").mkdir()
    secret_file = sub / "rahasia.txt"
    secret_file.write_text("ISI-RAHASIA-TIDAK-BOLEH-BOCOR", encoding="utf-8")
    db_file = sub / "klipin.db"
    db_file.write_bytes(b"SQLite format 3\x00rahasia")
    shutil.copy2(VALID_MP4, sub / "clip_uji.mp4")

    # Coba buat symlink sungguhan (jika OS/izin mengizinkan)
    link_dir = sub / "link_folder"
    link_video = sub / "link_video.mp4"
    real_symlinks_created = False
    try:
        os.symlink(sub / "sub_folder", link_dir)
        os.symlink(VALID_MP4, link_video)
        real_symlinks_created = True
    except OSError:
        real_symlinks_created = False

    resp = api.get("/api/v1/fs/list", params={"path": str(sub)})
    assert resp.status_code == 200
    body = resp.json()
    assert Path(body["path"]) == Path(os.path.abspath(str(sub)))
    assert Path(body["parent"]) == Path(os.path.abspath(str(tmp_path)))
    assert "ISI-RAHASIA-TIDAK-BOLEH-BOCOR" not in resp.text
    assert "SQLite format 3" not in resp.text

    names = [(e["type"], e["name"]) for e in body["entries"]]
    assert names == [("dir", "sub_folder"), ("file", "clip_uji.mp4")]
    file_entry = body["entries"][1]
    assert set(file_entry.keys()) == {"name", "path", "type", "size", "modified_at"}
    assert file_entry["size"] == VALID_MP4.stat().st_size

    if real_symlinks_created:
        # Symlink langsung sebagai target juga ditolak.
        assert api.get("/api/v1/fs/list", params={"path": str(link_dir)}).status_code == 400
        assert api.post("/api/v1/streams/local", json={"path": str(link_video)}).status_code == 400
    else:
        # Verifikasi penolakan symlink lewat simulasi os.lstat saat izin symlink Windows tidak aktif.
        fake_st = os.stat_result((stat.S_IFLNK | 0o777, 0, 0, 1, 0, 0, 0, 0, 0, 0))
        monkeypatch.setattr(os, "lstat", lambda _p: fake_st)
        assert api.get("/api/v1/fs/list", params={"path": str(sub)}).status_code == 400
        assert api.post("/api/v1/streams/local", json={"path": str(VALID_MP4)}).status_code == 400
