"""T-046: handler `render` (`purpose=final`), endpoint render, media video/srt. TC-037–TC-040."""

import json
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import text

from klipin.media import probe
from klipin.worker.loop import claim, run_job
from tests.conftest import TOKEN

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
GAMING = FIXTURES / "gaming_facecam_30s.mp4"
PODCAST = FIXTURES / "podcast_two_faces_30s.mp4"
CORRUPT = FIXTURES / "corrupt.mp4"


def q(engine, sql: str, **params):
    with engine.connect() as conn:
        return conn.execute(text(sql), params).all()


def make_60s_video(src: Path, dst: Path) -> Path:
    """Bangun video sumber 60 detik (copy video + AAC penuh) untuk uji TC-037."""
    subprocess.run(
        [
            probe.ffmpeg_bin(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-stream_loop",
            "1",
            "-i",
            str(src),
            "-f",
            "lavfi",
            "-t",
            "60",
            "-i",
            "anullsrc=channel_layout=stereo:sample_rate=44100",
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-t",
            "60",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            str(dst),
        ],
        check=True,
    )
    return dst


def ffprobe_json(path: Path) -> dict:
    raw = subprocess.run(
        [
            probe.ffprobe_bin(),
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,codec_name,width,height",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return json.loads(raw)


@pytest.fixture
def setup_stream(engine, tmp_path):
    gaming_60 = make_60s_video(GAMING, tmp_path / "gaming_60s.mp4")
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
                "title, status, video_path, video_width, video_height, duration_ms, detected_language) "
                "VALUES (1, 4, 'vod_url', 'youtube', 'https://youtu.be/x', 'Stream Horor', "
                "'ready', :v, 960, 540, 60000, 'id')"
            ),
            {"v": str(gaming_60)},
        )
        conn.execute(
            text(
                "INSERT INTO cam_regions (source_stream_id, role, x, y, w, h, confidence) VALUES "
                "(1, 'cam', 0.72, 0.05, 0.25, 0.30, 0.9), "
                "(1, 'content', 0.0, 0.0, 1.0, 1.0, 0.9)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO transcription_chunks (id, source_stream_id, chunk_index, "
                "start_ms, end_ms, status) VALUES (1, 1, 0, 0, 60000, 'done')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO transcript_segments (id, source_stream_id, chunk_id, "
                "start_ms, end_ms, speaker, text) VALUES (1, 1, 1, 1000, 4000, 'S1', 'halo semua')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO transcript_words (source_stream_id, segment_id, start_ms, end_ms, "
                "word, confidence) VALUES "
                "(1, 1, 1000, 1800, 'halo', 0.95), "
                "(1, 1, 2000, 3200, 'semua', 0.95)"
            )
        )
        # Klip 1: approved 60 detik; Klip 2: candidate 30 detik; Klip 3: approved 20 detik
        conn.execute(
            text(
                "INSERT INTO clips (id, source_stream_id, origin, status, start_ms, end_ms, score, "
                "layout_preset_id, subtitle_style_id, title) VALUES "
                "(1, 1, 'auto', 'approved', 0, 60000, 90, 1, 2, 'Jumpscare Brutal!'), "
                "(2, 1, 'auto', 'candidate', 10000, 40000, 80, 1, 2, 'Masih Kandidat'), "
                "(3, 1, 'auto', 'approved', 20000, 40000, 75, 1, 2, 'Klip Kedua')"
            )
        )
    return engine, gaming_60


def test_tc037_render_approved_60s_clip_produces_mp4_and_srt(api, setup_stream, home):
    db, _ = setup_stream
    r = api.post("/api/v1/clips/1/render")
    assert r.status_code == 202
    body = r.json()
    assert body["clip"] == {"id": 1, "status": "rendering"}
    assert body["job"]["job_type"] == "render" and body["job"]["status"] == "queued"

    ctx = claim(db, heavy=True)
    assert ctx is not None and ctx.id == body["job"]["id"]
    run_job(ctx)

    detail = api.get("/api/v1/clips/1").json()
    assert detail["status"] == "rendered"
    assert detail["render_error"] is None
    assert detail["output"]["video_url"] == "/api/v1/media/clips/1/video"
    assert detail["output"]["srt_url"] == "/api/v1/media/clips/1/srt"

    row = q(db, "SELECT output_video_path, output_srt_path FROM clips WHERE id = 1")[0]
    mp4_path, srt_path = Path(row[0]), Path(row[1])
    assert mp4_path.is_file() and srt_path.is_file()
    expected_prefix = f"{datetime.now(UTC).strftime('%Y-%m-%d')}_namastreamer_jumpscare-brutal"
    assert mp4_path.stem == expected_prefix and srt_path.stem == expected_prefix
    assert srt_path.read_text(encoding="utf-8").strip().endswith("halo semua")

    info = ffprobe_json(mp4_path)
    video_stream = next(s for s in info["streams"] if s["codec_type"] == "video")
    audio_stream = next(s for s in info["streams"] if s["codec_type"] == "audio")
    assert (video_stream["width"], video_stream["height"]) == (1080, 1920)
    assert video_stream["codec_name"] == "h264"
    assert audio_stream["codec_name"] == "aac"
    dur_s = float(info["format"]["duration"])
    assert abs(dur_s - 60.0) <= 0.1

    # Endpoint media video (inline, Range, & ?download=1) dan .srt
    full = api.get("/api/v1/media/clips/1/video")
    assert full.status_code == 200 and full.headers["content-type"] == "video/mp4"
    assert len(full.content) == mp4_path.stat().st_size
    dl = api.get(f"/api/v1/media/clips/1/video?download=1&t={TOKEN}", headers={"X-Klipin-Token": ""})
    assert dl.status_code == 200
    assert "attachment" in dl.headers["content-disposition"]
    assert mp4_path.name in dl.headers["content-disposition"]
    part = api.get("/api/v1/media/clips/1/video", headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and len(part.content) == 100
    srt_resp = api.get("/api/v1/media/clips/1/srt")
    assert srt_resp.status_code == 200 and "halo semua" in srt_resp.text


def test_tc038_render_candidate_clip_rejected(api, setup_stream):
    r = api.post("/api/v1/clips/2/render")
    assert r.status_code == 409
    err = r.json()["error"]
    assert err["code"] == "INVALID_STATE"
    assert err["message"] == "Setujui klip dulu sebelum render."


def test_tc039_render_ffmpeg_failure_marks_render_failed_and_retry_works(api, setup_stream):
    db, valid_video = setup_stream
    with db.begin() as conn:
        conn.execute(text("UPDATE source_streams SET video_path = :p WHERE id = 1"), {"p": str(CORRUPT)})

    r = api.post("/api/v1/clips/3/render")
    assert r.status_code == 202
    job_id = r.json()["job"]["id"]

    ctx = claim(db, heavy=True)
    assert ctx is not None
    run_job(ctx)

    job_row = api.get(f"/api/v1/jobs/{job_id}").json()
    assert job_row["status"] == "failed" and job_row["error_message"]
    clip_detail = api.get("/api/v1/clips/3").json()
    assert clip_detail["status"] == "render_failed" and clip_detail["render_error"]

    # Pulihkan file sumber lalu jalankan retry
    with db.begin() as conn:
        conn.execute(text("UPDATE source_streams SET video_path = :p WHERE id = 1"), {"p": str(valid_video)})
    retry = api.post(f"/api/v1/jobs/{job_id}/retry")
    assert retry.status_code == 202
    assert api.get("/api/v1/clips/3").json()["status"] == "rendering"

    retry_ctx = claim(db, heavy=True)
    assert retry_ctx is not None and retry_ctx.id == retry.json()["job"]["id"]
    run_job(retry_ctx)
    assert api.get("/api/v1/clips/3").json()["status"] == "rendered"


def test_tc040_render_idempotent_render_approved_and_cancel(api, setup_stream):
    db, _ = setup_stream
    first = api.post("/api/v1/clips/1/render")
    second = api.post("/api/v1/clips/1/render")
    assert first.status_code == 202 and second.status_code == 200
    assert first.json()["job"]["id"] == second.json()["job"]["id"]
    assert q(db, "SELECT count(*) FROM jobs WHERE clip_id = 1 AND job_type = 'render'")[0][0] == 1

    # Cancel mengembalikan klip ke status approved (03-user-flow §4.3)
    cancelled = api.post(f"/api/v1/jobs/{first.json()['job']['id']}/cancel")
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    assert api.get("/api/v1/clips/1").json()["status"] == "approved"

    # Batch render-approved menjadwalkan Klip 1 & Klip 3 saja (bukan candidate Klip 2)
    batch = api.post("/api/v1/streams/1/clips/render-approved")
    assert batch.status_code == 202
    assert [j["clip_id"] for j in batch.json()["jobs"]] == [1, 3]
    assert batch.json()["skipped"] == []

    # SOURCE_DELETED di skip saat batch
    with db.begin() as conn:
        conn.execute(text("UPDATE source_streams SET source_deleted_at = '2026-11-21T00:00:00Z' WHERE id = 1"))
        conn.execute(text("UPDATE clips SET status = 'approved' WHERE id = 3"))
    skipped = api.post("/api/v1/streams/1/clips/render-approved").json()
    assert skipped["skipped"] == [{"clip_id": 3, "reason": "SOURCE_DELETED"}]


def test_render_podcast_dynamic_crop_pipeline(api, setup_stream):
    db, _ = setup_stream
    with db.begin() as conn:
        podcast_preset = conn.execute(
            text("SELECT id FROM layout_presets WHERE code = 'podcast'")
        ).scalar()
        conn.execute(
            text("UPDATE source_streams SET video_path = :v WHERE id = 1"),
            {"v": str(PODCAST)},
        )
        conn.execute(
            text("UPDATE clips SET layout_preset_id = :p, start_ms = 0, end_ms = 16000 WHERE id = 3"),
            {"p": podcast_preset},
        )
    r = api.post("/api/v1/clips/3/render")
    assert r.status_code == 202
    start_t = time.monotonic()
    ctx = claim(db, heavy=True)
    run_job(ctx)
    assert time.monotonic() - start_t < 60
    assert api.get("/api/v1/clips/3").json()["status"] == "rendered"
