"""T-052: endpoint Penanda Live + transkripsi berrentang saat live & tanpa kata ganda. TC-009, TC-010."""

import subprocess
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import text

from klipin import secrets
from klipin.api.routes.events import ChangeTracker
from klipin.media import probe
from klipin.providers.transcriber import AudioChunk, FakeTranscriber
from klipin.worker.handlers import transcribe
from klipin.worker.loop import claim, run_job
from klipin.worker.pipeline import create_job

AUDIO_25MIN = Path(__file__).resolve().parents[1] / "fixtures" / "audio_25min_scream_at_10.flac"


def _q(engine, sql, **params):
    with engine.connect() as conn:
        return conn.execute(text(sql), params).all()


def _seed_recording_stream(
    engine,
    *,
    stream_id: int = 1,
    duration_ms: int = 120_000,
    status: str = "recording",
    checkpoint_recorded_ms: int | None = None,
) -> int:
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO channels (id, platform, external_id, name) "
                 "VALUES (1, 'youtube', 'UClive1', 'StreamerLive')"),
        )
        conn.execute(
            text(
                "INSERT INTO source_streams (id, channel_id, source_type, platform, source_url, "
                "title, status, duration_ms) VALUES (:id, 1, 'live_url', 'youtube', "
                "'https://youtube.com/live/uji', 'Live Uji', :st, :d)"
            ),
            {"id": stream_id, "st": status, "d": duration_ms},
        )
        cp = (
            f'{{"recorded_ms": {checkpoint_recorded_ms}, "ended": false}}'
            if checkpoint_recorded_ms is not None
            else None
        )
        job_id = conn.execute(
            text(
                "INSERT INTO jobs (job_type, status, source_stream_id, is_heavy, checkpoint) "
                "VALUES ('record_live', 'running', :s, 1, :cp) RETURNING id"
            ),
            {"s": stream_id, "cp": cp},
        ).scalar()
    return int(job_id)


def test_tc009_last_60_seconds_marker_creates_clip_light_job_sse_and_no_duplicates(
    api, engine, home, memory_keyring, monkeypatch,
):
    secrets.set_secret("transcriber_api_key", "kunci-uji")
    live_job_id = _seed_recording_stream(engine, duration_ms=120_000)

    tracker = ChangeTracker(datetime.now(UTC) - timedelta(seconds=1))
    with engine.connect() as conn:
        tracker.poll(conn, datetime.now(UTC))

    resp = api.post(
        "/api/v1/streams/1/markers",
        json={"kind": "last_n_seconds", "seconds": 60},
    )
    assert resp.status_code == 201
    body = resp.json()

    assert body["info"] is None
    assert body["marker"]["kind"] == "last_n_seconds"
    assert (body["marker"]["start_ms"], body["marker"]["end_ms"]) == (60_000, 120_000)
    assert body["clip"]["origin"] == "live_marker"
    assert body["clip"]["status"] == "candidate"
    assert (body["clip"]["start_ms"], body["clip"]["end_ms"]) == (60_000, 120_000)
    assert body["job"]["job_type"] == "transcribe"
    assert body["job"]["is_heavy"] is False
    assert body["job"]["status"] == "queued"
    assert (body["job"]["scope_start_ms"], body["job"]["scope_end_ms"]) == (60_000, 120_000)

    with engine.connect() as conn:
        events = tracker.poll(conn, datetime.now(UTC))
    clip_created = [payload for ev, payload in events if ev == "clip.created"]
    assert len(clip_created) == 1
    assert clip_created[0]["id"] == body["clip"]["id"]
    assert clip_created[0]["origin"] == "live_marker"
    assert clip_created[0]["status"] == "candidate"

    # Jalankan Job ringan sementara Job berat record_live masih running.
    fake_live = FakeTranscriber()
    monkeypatch.setattr(transcribe, "get_transcriber", lambda _eng: fake_live)
    assert claim(engine, heavy=True) is None
    ctx = claim(engine, heavy=False)
    assert ctx is not None and ctx.id == body["job"]["id"]
    run_job(ctx)

    assert _q(engine, "SELECT status FROM jobs WHERE id = :j", j=body["job"]["id"]) == [("succeeded",)]
    assert _q(engine, "SELECT status FROM jobs WHERE id = :j", j=live_job_id) == [("running",)]
    assert _q(engine, "SELECT status FROM source_streams WHERE id = 1") == [("recording",)]
    assert [(c.start_ms, c.end_ms) for c in fake_live.calls] == [(60_000, 120_000)]

    scoped_words = _q(
        engine,
        "SELECT start_ms, end_ms, word FROM transcript_words ORDER BY start_ms, id",
    )
    assert scoped_words
    assert all(60_000 <= w[0] < 120_000 for w in scoped_words)

    # Setelah rekaman selesai (3 menit), transkripsi seluruh stream tidak mengulang [60s..120s].
    with engine.begin() as conn:
        conn.execute(
            text(
                "UPDATE source_streams SET status = 'processing', video_path = :v, "
                "duration_ms = 180000 WHERE id = 1"
            ),
            {"v": str(AUDIO_25MIN)},
        )
        conn.execute(text("UPDATE jobs SET status = 'succeeded' WHERE id = :j"), {"j": live_job_id})
        full_job_id = create_job(conn, "transcribe", 1)

    fake_full = FakeTranscriber()
    monkeypatch.setattr(transcribe, "get_transcriber", lambda _eng: fake_full)
    full_ctx = claim(engine, heavy=True)
    assert full_ctx is not None and full_ctx.id == full_job_id
    run_job(full_ctx)

    assert _q(engine, "SELECT status FROM jobs WHERE id = :j", j=full_job_id) == [("succeeded",)]
    assert [(c.start_ms, c.end_ms) for c in fake_full.calls] == [(0, 60_000), (120_000, 180_000)]

    all_words = [
        tuple(r)
        for r in _q(engine, "SELECT start_ms, end_ms, word FROM transcript_words ORDER BY start_ms, id")
    ]
    starts = [w[0] for w in all_words]
    assert len(starts) == len(set(starts))
    expected_full = FakeTranscriber().transcribe(AudioChunk(Path("x"), 0, 0, 180_000))
    expected_words = [
        (w.start_ms, w.end_ms, w.word)
        for u in expected_full.utterances
        for w in u.words
    ]
    assert all_words == expected_words


def test_tc010_marker_when_recording_only_20_seconds_clamps_range_and_returns_info(api, engine):
    _seed_recording_stream(engine, duration_ms=20_000)

    resp = api.post(
        "/api/v1/streams/1/markers",
        json={"kind": "last_n_seconds", "seconds": 60},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["info"] == "Rekaman baru 20 detik"
    assert (body["marker"]["start_ms"], body["marker"]["end_ms"]) == (0, 20_000)
    assert (body["clip"]["start_ms"], body["clip"]["end_ms"]) == (0, 20_000)
    assert (body["job"]["scope_start_ms"], body["job"]["scope_end_ms"]) == (0, 20_000)
    assert body["job"]["is_heavy"] is False


def test_start_end_marker_flow_over_3min_warning_trim_and_list(api, engine):
    _seed_recording_stream(engine, duration_ms=10_000)

    # Penanda pertama saat menit ke-0:10 -> dibuka, belum ada Klip/Job.
    r1 = api.post("/api/v1/streams/1/markers", json={"kind": "start_end"})
    assert r1.status_code == 201
    b1 = r1.json()
    marker_id = b1["marker"]["id"]
    assert b1["marker"]["start_ms"] == 10_000
    assert b1["marker"]["end_ms"] is None
    assert b1["clip"] is None and b1["job"] is None

    # Tidak boleh membuka penanda start_end kedua selama yang pertama belum ditutup.
    dup = api.post("/api/v1/streams/1/markers", json={"kind": "start_end"})
    assert dup.status_code == 409
    assert dup.json()["error"]["code"] == "INVALID_STATE"

    # Posisi rekaman maju ke 205 detik -> durasi penanda 195 detik (> 3 menit).
    with engine.begin() as conn:
        conn.execute(text("UPDATE source_streams SET duration_ms = 205000 WHERE id = 1"))

    r2 = api.patch(f"/api/v1/markers/{marker_id}", json={"end": True})
    assert r2.status_code == 200
    b2 = r2.json()
    assert (b2["marker"]["start_ms"], b2["marker"]["end_ms"]) == (10_000, 205_000)
    assert b2["warning"] == "Durasi melebihi 3 menit"
    assert b2["clip"]["status"] == "candidate"
    assert b2["clip"]["duration_ms"] == 195_000
    assert b2["job"]["job_type"] == "transcribe"
    assert b2["job"]["is_heavy"] is False
    assert (b2["job"]["scope_start_ms"], b2["job"]["scope_end_ms"]) == (10_000, 205_000)

    clip_id = b2["clip"]["id"]
    # BR-004: Klip > 3 menit tidak bisa disetujui sebelum dipangkas.
    app_err = api.post(f"/api/v1/clips/{clip_id}/approve")
    assert app_err.status_code == 400
    assert app_err.json()["error"]["code"] == "VALIDATION_ERROR"

    trim = api.patch(f"/api/v1/clips/{clip_id}", json={"end_ms": 95_000})
    assert trim.status_code == 200
    approved = api.post(f"/api/v1/clips/{clip_id}/approve")
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"

    # Tambahkan penanda last_n_seconds di posisi sekarang lalu cek GET /markers.
    r3 = api.post("/api/v1/streams/1/markers", json={"kind": "last_n_seconds"})
    assert r3.status_code == 201
    assert (r3.json()["marker"]["start_ms"], r3.json()["marker"]["end_ms"]) == (145_000, 205_000)

    listed = api.get("/api/v1/streams/1/markers")
    assert listed.status_code == 200
    items = listed.json()["items"]
    assert [(it["id"], it["kind"], it["start_ms"], it["clip_status"]) for it in items] == [
        (marker_id, "start_end", 10_000, "approved"),
        (r3.json()["marker"]["id"], "last_n_seconds", 145_000, "candidate"),
    ]


def test_transcribe_extracts_audio_from_live_ts_segments(
    engine, home, memory_keyring, monkeypatch,
):
    secrets.set_secret("transcriber_api_key", "kunci-uji")
    _seed_recording_stream(engine, duration_ms=16_000)

    seg_dir = home / "streams" / "1" / "segments"
    seg_dir.mkdir(parents=True, exist_ok=True)
    for idx in range(2):
        seg_path = seg_dir / f"{idx:06d}.ts"
        rc = subprocess.run(
            [
                probe.ffmpeg_bin(),
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=16000:cl=mono",
                "-t",
                "8",
                "-c:a",
                "aac",
                "-f",
                "mpegts",
                str(seg_path),
            ],
            capture_output=True,
            check=False,
        )
        assert rc.returncode == 0 and seg_path.is_file()

    with engine.begin() as conn:
        job_id = create_job(
            conn,
            "transcribe",
            1,
            scope_start_ms=4_000,
            scope_end_ms=14_000,
            is_heavy=0,
        )

    fake = FakeTranscriber()
    monkeypatch.setattr(transcribe, "get_transcriber", lambda _eng: fake)
    ctx = claim(engine, heavy=False)
    assert ctx is not None and ctx.id == job_id
    run_job(ctx)

    assert _q(engine, "SELECT status FROM jobs WHERE id = :j", j=job_id) == [("succeeded",)]
    assert len(fake.calls) == 1
    assert fake.calls[0].path.is_file() and fake.calls[0].path.suffix == ".flac"
    assert (fake.calls[0].start_ms, fake.calls[0].end_ms) == (4_000, 14_000)
    # File concat sementara wajib bersih setelah ekstraksi selesai.
    assert not list((home / "streams" / "1" / "audio").glob("_concat_*.txt"))


def test_marker_validation_and_state_errors(api, engine):
    _seed_recording_stream(engine, stream_id=1, duration_ms=30_000, status="recording")
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO source_streams (id, source_type, platform, source_url, title, status) "
                "VALUES (2, 'vod_url', 'youtube', 'https://youtu.be/vod', 'VOD', 'ready')"
            )
        )

    for bad_sec in (10, 181):
        r = api.post(
            "/api/v1/streams/1/markers",
            json={"kind": "last_n_seconds", "seconds": bad_sec},
        )
        assert r.status_code == 400
        err = r.json()["error"]
        assert err["code"] == "VALIDATION_ERROR"
        assert err["message"] == "Pilih durasi antara 15 dan 180 detik."

    not_rec = api.post(
        "/api/v1/streams/2/markers",
        json={"kind": "last_n_seconds", "seconds": 30},
    )
    assert not_rec.status_code == 409
    assert not_rec.json()["error"]["code"] == "INVALID_STATE"

    assert api.post(
        "/api/v1/streams/999/markers",
        json={"kind": "last_n_seconds", "seconds": 30},
    ).status_code == 404
    assert api.patch("/api/v1/markers/999", json={"end": True}).status_code == 404
    assert api.get("/api/v1/streams/999/markers").status_code == 404


def test_plan_uncovered_chunks_edges():
    assert transcribe.plan_uncovered_chunks(0, 180_000, [(60_000, 120_000)]) == [
        transcribe.PlannedChunk(0, 0, 60_000, 0, 60_000),
        transcribe.PlannedChunk(1, 120_000, 180_000, 120_000, 180_001),
    ]
    # Seluruh rentang sudah done -> kosong.
    assert transcribe.plan_uncovered_chunks(60_000, 120_000, [(0, 150_000)]) == []
    # Retry potongan standar multi-chunk (TC-013) mempertahankan base_plan.
    base = transcribe.plan_chunks(0, 1_500_000)
    assert transcribe.plan_uncovered_chunks(0, 1_500_000, [(0, 602_000)]) == base
