"""T-046/T-047: handler `render` (`purpose=final|preview`), endpoint render & media. TC-037–TC-040, TC-065."""

import json
import subprocess
import time
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import text

from klipin.layout import crop_path
from klipin.layout.face_detect import FaceDetector
from klipin.media import probe
from klipin.worker.loop import claim, run_job
from tests.conftest import TOKEN

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
GAMING = FIXTURES / "gaming_facecam_30s.mp4"
IRL = FIXTURES / "irl_moving_face_30s.mp4"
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
    assert detail["needs_rerender"] is False
    assert detail["render_manifest"]["manifest_version"] == 1
    assert detail["render_manifest"]["output"]["encoder_settings"] == {
        "video_codec": "libx264",
        "preset": "veryfast",
        "audio_codec": "aac",
    }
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


def test_tc065_preview_render_5s_light_job_keeps_status_and_overwrites(api, setup_stream, home):
    db, _ = setup_stream

    assert api.get("/api/v1/media/clips/1/preview").status_code == 404

    r1 = api.post("/api/v1/clips/1/preview-render", json={"at_ms": 10000})
    assert r1.status_code == 202
    j1 = r1.json()["job"]
    assert j1["job_type"] == "render"
    assert j1["purpose"] == "preview"
    assert j1["is_heavy"] is False
    assert j1["preview_at_ms"] == 10000
    assert api.get("/api/v1/clips/1").json()["status"] == "approved"

    # Pratinjau baru saat Job sebelumnya masih queued membatalkan Job lama + clamp ke [start, end-5000]
    r2 = api.post("/api/v1/clips/1/preview-render", json={"at_ms": 58000})
    assert r2.status_code == 202
    j2 = r2.json()["job"]
    assert j2["preview_at_ms"] == 55000
    assert q(db, "SELECT status FROM jobs WHERE id = :id", id=j1["id"])[0][0] == "cancelled"

    # Harus diklaim sebagai Job ringan (is_heavy=0), bukan heavy slot
    assert claim(db, heavy=True) is None
    ctx = claim(db, heavy=False)
    assert ctx is not None and ctx.id == j2["id"]
    run_job(ctx)

    preview_path = home / "streams" / "1" / "previews" / "clip_1.mp4"
    assert preview_path.is_file()
    info = ffprobe_json(preview_path)
    v_stream = next(s for s in info["streams"] if s["codec_type"] == "video")
    a_stream = next(s for s in info["streams"] if s["codec_type"] == "audio")
    assert (v_stream["width"], v_stream["height"]) == (1080, 1920)
    assert v_stream["codec_name"] == "h264" and a_stream["codec_name"] == "aac"
    assert abs(float(info["format"]["duration"]) - 5.0) <= 0.1

    clip_row = q(db, "SELECT status, output_video_path, output_srt_path, render_manifest FROM clips WHERE id = 1")[0]
    assert clip_row == ("approved", None, None, None)

    media_ok = api.get(f"/api/v1/media/clips/1/preview?t={TOKEN}", headers={"X-Klipin-Token": ""})
    assert media_ok.status_code == 200
    assert media_ok.headers["content-type"] == "video/mp4"
    assert media_ok.headers["cache-control"] == "no-store"
    assert len(media_ok.content) == preview_path.stat().st_size

    part = api.get("/api/v1/media/clips/1/preview", headers={"Range": "bytes=0-99"})
    assert part.status_code == 206 and len(part.content) == 100

    # Pratinjau ketiga pada detik awal menimpa file lama & memuat subtitle ASS
    first_bytes = media_ok.content
    r3 = api.post("/api/v1/clips/1/preview-render", json={"at_ms": 0})
    assert r3.status_code == 202 and r3.json()["job"]["preview_at_ms"] == 0
    ctx3 = claim(db, heavy=False)
    assert ctx3 is not None and ctx3.id == r3.json()["job"]["id"]
    run_job(ctx3)
    assert preview_path.read_bytes() != first_bytes
    assert api.get("/api/v1/clips/1").json()["status"] == "approved"

    # Rendering dan SOURCE_DELETED ditolak 409
    with db.begin() as conn:
        conn.execute(text("UPDATE clips SET status = 'rendering' WHERE id = 1"))
    busy = api.post("/api/v1/clips/1/preview-render", json={"at_ms": 1000})
    assert busy.status_code == 409 and busy.json()["error"]["code"] == "INVALID_STATE"

    with db.begin() as conn:
        conn.execute(text("UPDATE clips SET status = 'approved' WHERE id = 1"))
        conn.execute(text("UPDATE source_streams SET source_deleted_at = '2026-11-22T00:00:00Z' WHERE id = 1"))
    deleted = api.post("/api/v1/clips/1/preview-render", json={"at_ms": 1000})
    assert deleted.status_code == 409 and deleted.json()["error"]["code"] == "SOURCE_DELETED"


def test_tc067_render_manifest_and_needs_rerender_when_style_changes(api, setup_stream):
    db, _ = setup_stream

    # Buat Gaya Subtitle kustom lalu pasang ke Klip 3
    created_style = api.post(
        "/api/v1/subtitle-styles",
        json={"name": "Kustom Manifest", "source_style_id": 2},
    )
    assert created_style.status_code == 201
    style_id = created_style.json()["id"]
    assert api.patch("/api/v1/clips/3", json={"subtitle_style_id": style_id}).status_code == 200

    # Render final pertama -> manifest tersimpan, needs_rerender=false
    r1 = api.post("/api/v1/clips/3/render")
    assert r1.status_code == 202
    run_job(claim(db, heavy=True))

    d1 = api.get("/api/v1/clips/3").json()
    assert d1["status"] == "rendered"
    assert d1["needs_rerender"] is False
    assert d1["render_manifest"] is not None
    first_hash = d1["render_manifest"]["input_hash"]
    assert d1["render_manifest"]["inputs"]["subtitle_style"]["id"] == style_id

    # Ubah Gaya Subtitle yang dipakai -> status Klip tetap rendered, needs_rerender jadi true
    patched_style = api.patch(f"/api/v1/subtitle-styles/{style_id}", json={"font_size": 76})
    assert patched_style.status_code == 200

    d2 = api.get("/api/v1/clips/3").json()
    assert d2["status"] == "rendered"
    assert d2["needs_rerender"] is True

    # Render ulang -> manifest baru dengan input_hash terbaru, needs_rerender kembali false
    r2 = api.post("/api/v1/clips/3/render")
    assert r2.status_code == 202
    run_job(claim(db, heavy=True))

    d3 = api.get("/api/v1/clips/3").json()
    assert d3["status"] == "rendered"
    assert d3["needs_rerender"] is False
    assert d3["render_manifest"]["input_hash"] != first_hash
    assert d3["render_manifest"]["inputs"]["subtitle_style"]["font_size"] == 76


def test_render_manifest_tracks_transcript_words(api, setup_stream):
    db, _ = setup_stream
    assert api.post("/api/v1/clips/1/render").status_code == 202
    run_job(claim(db, heavy=True))
    d1 = api.get("/api/v1/clips/1").json()
    assert d1["status"] == "rendered" and d1["needs_rerender"] is False
    assert d1["render_manifest"]["inputs"]["transcript_sha256"]

    # kata transkrip di rentang Klip berubah (mis. "Lengkapi transkrip") -> perlu render ulang
    with db.begin() as conn:
        conn.execute(text("UPDATE transcript_words SET word = 'halo!' WHERE word = 'halo'"))
    assert api.get("/api/v1/clips/1").json()["needs_rerender"] is True

    # Manifest lama tanpa transcript_sha256 tidak ditandai render ulang hanya karena kunci baru
    from klipin import render_manifest

    with db.begin() as conn:
        inputs = render_manifest.build_inputs(conn, 1)
        inputs.pop("transcript_sha256")
        old = {**d1["render_manifest"], "inputs": inputs,
               "input_hash": render_manifest.sha256_json(inputs)}
        conn.execute(text("UPDATE clips SET render_manifest = :m WHERE id = 1"),
                     {"m": render_manifest.canonical_json(old)})
    assert api.get("/api/v1/clips/1").json()["needs_rerender"] is False


def test_render_writes_custom_subtitle_xy_position_to_ass(api, setup_stream, home):
    db, _ = setup_stream
    patch = api.patch(
        "/api/v1/clips/1",
        json={
            "subtitle_overrides": {
                "words": {},
                "line_breaks_after_word_ids": [],
                "position_x_pct": 25,
                "position_y_pct": 30,
            }
        },
    )
    assert patch.status_code == 200

    res = api.post("/api/v1/clips/1/preview-render", json={"at_ms": 0})
    assert res.status_code == 202
    job_id = res.json()["job"]["id"]
    ctx = claim(db, heavy=False)
    assert ctx is not None and ctx.id == job_id
    run_job(ctx)

    ass_file = home / "streams" / "1" / "render" / f"clip_1_preview_{job_id}.ass"
    assert ass_file.is_file()
    assert "{\\an5\\pos(270,576)}" in ass_file.read_text(encoding="utf-8")


def test_crop_path_preview_irl_is_cached(api, setup_stream, home):
    db, _ = setup_stream
    with db.begin() as conn:
        conn.execute(
            text("UPDATE source_streams SET video_path = :v, video_width = 960, video_height = 540 WHERE id = 1"),
            {"v": str(IRL)},
        )
        conn.execute(text("UPDATE clips SET start_ms = 0, end_ms = 16000 WHERE id = 3"))

    r1 = api.get("/api/v1/clips/3/crop-path?preset=irl")
    assert r1.status_code == 200
    body = r1.json()
    assert body["preset"] == "irl"
    assert body["faces_found"] > 0
    assert len(body["points"]) > 0
    assert body["crop_w_pct"] == pytest.approx(304 / 960, abs=0.01)

    cached = list((home / "streams" / "1" / "cache").glob("crop_path_3_irl_*.json"))
    assert len(cached) == 1

    r2 = api.get("/api/v1/clips/3/crop-path?preset=irl")
    assert r2.status_code == 200 and r2.json() == body


def test_render_podcast_tracks_active_speaker_automatically(api, setup_stream, home):
    db, _ = setup_stream
    with db.begin() as conn:
        podcast_preset = conn.execute(
            text("SELECT id FROM layout_presets WHERE code = 'podcast'")
        ).scalar()
        conn.execute(
            text("UPDATE source_streams SET video_path = :v, video_width = 960, video_height = 540 WHERE id = 1"),
            {"v": str(PODCAST)},
        )
        conn.execute(
            text("UPDATE clips SET layout_preset_id = :p, start_ms = 0, end_ms = 16000 WHERE id = 3"),
            {"p": podcast_preset},
        )

    res = api.post("/api/v1/clips/3/preview-render", json={"at_ms": 0})
    assert res.status_code == 202
    job_id = res.json()["job"]["id"]
    ctx = claim(db, heavy=False)
    assert ctx is not None and ctx.id == job_id
    run_job(ctx)

    cmd_file = home / "streams" / "1" / "render" / f"clip_3_preview_{job_id}_cmd.txt"
    assert cmd_file.is_file()
    first_x = int(cmd_file.read_text(encoding="utf-8").splitlines()[0].split()[-1].rstrip(";"))
    # Tanpa kotak region manual pun, pelacakan visual otomatis menunjuk pembicara awal di sisi kiri.
    assert first_x <= 250


def test_crop_path_preview_podcast_uses_visual_activity(api, setup_stream, home):
    db, _ = setup_stream
    with db.begin() as conn:
        podcast_preset = conn.execute(
            text("SELECT id FROM layout_presets WHERE code = 'podcast'")
        ).scalar()
        conn.execute(
            text("UPDATE source_streams SET video_path = :v, video_width = 960, video_height = 540 WHERE id = 1"),
            {"v": str(PODCAST)},
        )
        conn.execute(
            text("UPDATE clips SET layout_preset_id = :p, start_ms = 0, end_ms = 16000 WHERE id = 3"),
            {"p": podcast_preset},
        )

    res = api.get("/api/v1/clips/3/crop-path?preset=podcast")
    assert res.status_code == 200
    body = res.json()
    assert body["preset"] == "podcast"
    assert body["active_source"] == "visual"
    assert body["faces_found"] > 0
    assert body["points"]
    assert body["points"][0]["x_pct"] <= 0.26
    _, path, _, _ = crop_path.analyze_podcast(PODCAST, 0, 16_000, FaceDetector().detect, [], 960, 540)
    assert [(p["t_ms"], p["x_pct"]) for p in body["points"]] == [(t, round(x / 960, 5)) for t, x in path.points]
    assert all(0.0 <= p["x_pct"] <= 1.0 for p in body["points"])
    cached = list((home / "streams" / "1" / "cache").glob("crop_path_3_podcast_*.json"))
    assert len(cached) == 1


def test_render_without_subtitles_skips_ass_burnin(api, setup_stream, home):
    db, _ = setup_stream
    clip = api.patch(
        "/api/v1/clips/3",
        json={
            "subtitle_overrides": {
                "words": {},
                "line_breaks_after_word_ids": [],
                "enabled": False,
            }
        },
    )
    assert clip.status_code == 200

    res = api.post("/api/v1/clips/3/render")
    assert res.status_code == 202
    job_id = res.json()["job"]["id"]
    ctx = claim(db, heavy=True)
    assert ctx is not None and ctx.id == job_id
    run_job(ctx)

    render_dir = home / "streams" / "1" / "render"
    assert not list(render_dir.glob(f"clip_3_final_{job_id}.ass"))
    detail = api.get("/api/v1/clips/3").json()
    assert detail["status"] == "rendered"
    srt = Path(
        db.connect().execute(text("SELECT output_srt_path FROM clips WHERE id = 3")).scalar()
    )
    assert srt.is_file()
    assert srt.read_text(encoding="utf-8") == ""


# --- Keputusan #102: volume Klip disamakan ---------------------------------------------------

def loudness(path: Path) -> tuple[float, float]:
    """(LUFS, puncak sampel dBFS) seluruh file."""
    err = subprocess.run(
        [probe.ffmpeg_bin(), "-hide_banner", "-nostats", "-i", str(path), "-vn", "-af",
         "loudnorm=print_format=json,volumedetect", "-f", "null", "-"],
        capture_output=True, text=True, check=True).stderr
    info = json.loads(err[err.rindex("{"):err.rindex("}") + 1])
    return float(info["input_i"]), float(info["input_tp"])


@pytest.mark.parametrize(("source_db", "source_volume"), [(0, 100), (-10, 100), (0, 50)])
def test_render_evens_out_loudness(api, setup_stream, home, tmp_path, source_db, source_volume):
    engine, _ = setup_stream
    video = tmp_path / "bunyi.mp4"
    subprocess.run(
        [probe.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y", "-i", str(GAMING),
         "-f", "lavfi", "-i", "anoisesrc=r=48000:c=pink:a=0.9:d=30:seed=1",
         "-map", "0:v", "-map", "1:a", "-af", f"volume={source_db}dB", "-t", "30",
         "-c:v", "copy", "-c:a", "aac", str(video)], check=True)
    with engine.begin() as conn:
        conn.execute(text("UPDATE source_streams SET video_path = :v, duration_ms = 30000"),
                     {"v": str(video)})
        conn.execute(text("UPDATE clips SET start_ms = 0, end_ms = 15000, "
                          "source_volume_pct = :p WHERE id = 3"), {"p": source_volume})
    assert api.post("/api/v1/clips/3/render", json={}).status_code in (200, 202)
    run_job(claim(engine, heavy=True))
    status, out = q(engine, "SELECT status, output_video_path FROM clips WHERE id = 3")[0]
    assert status == "rendered"
    lufs, peak = loudness(Path(out))
    expected = -14 if source_volume == 100 else -20  # 50% pilihan pengguna tetap berlaku
    assert abs(lufs - expected) < 1.5
    assert peak <= 0
