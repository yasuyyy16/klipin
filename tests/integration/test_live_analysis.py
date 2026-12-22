"""FR-013 / TC-064: analisis live bertahap per blok dan pipeline penuh setelah rekaman berhenti."""

import subprocess
from pathlib import Path

import pytest
from sqlalchemy import text

from klipin import secrets
from klipin.media.probe import ffmpeg_bin
from klipin.providers.llm import FakeJudge
from klipin.worker import pipeline
from klipin.worker.handlers import score_highlights as sh
from klipin.worker.loop import Worker

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
AUDIO = FIXTURES / "audio_25min_scream_at_10.flac"  # teriakan 10:00–10:03
BLOCK = (600_000, 900_000)


def q(engine, sql, **params):
    with engine.connect() as conn:
        return conn.execute(text(sql), params).all()


@pytest.fixture(scope="module")
def live_segments(tmp_path_factory) -> Path:
    """Segmen .ts 60 dtk untuk menit 0–15, seperti hasil record_live."""
    out = tmp_path_factory.mktemp("segments")
    # Satu proses per segmen: `-f segment` macet di runner Windows CI (FFmpeg dari Chocolatey).
    for i in range(15):
        subprocess.run([ffmpeg_bin(), "-hide_banner", "-nostdin", "-loglevel", "error",
                        "-ss", str(i * 60), "-t", "60", "-i", str(AUDIO), "-c:a", "aac",
                        "-output_ts_offset", str(i * 60), "-f", "mpegts", str(out / f"{i:06d}.ts")],
                       check=True, timeout=60)
    return out


@pytest.fixture
def db(engine, home, memory_keyring, monkeypatch, live_segments):
    secrets.set_secret("transcriber_api_key", "kunci-uji")
    judge = FakeJudge()
    monkeypatch.setattr(sh, "get_judge", lambda engine: judge)
    seg_dir = home / "streams" / "1" / "segments"
    seg_dir.mkdir(parents=True)
    for seg in live_segments.iterdir():
        (seg_dir / seg.name).write_bytes(seg.read_bytes())
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO source_streams (id, source_type, platform, source_url, title, status, "
            "duration_ms, detected_language, live_analysis_enabled) VALUES (1, 'live_url', "
            "'youtube', 'https://youtu.be/live', 'Live', 'recording', 900000, 'id', 1)"))
        conn.execute(text(  # Kandidat lama: satu di luar blok, satu di dalam blok
            "INSERT INTO clips (id, source_stream_id, origin, status, start_ms, end_ms, score, "
            "layout_preset_id, subtitle_style_id) VALUES "
            "(50, 1, 'auto', 'candidate', 100000, 130000, 70, 1, 1), "
            "(51, 1, 'auto', 'candidate', 700000, 730000, 10, 1, 1)"))
    return engine


def run_until_idle(engine, timeout=60.0):
    import time
    worker = Worker(engine)
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        worker.tick()
        busy = q(engine, "SELECT count(*) FROM jobs WHERE status IN ('queued', 'running')")[0][0]
        if not busy and not worker.active:
            return
        time.sleep(0.01)
    raise AssertionError("Job tidak selesai")


def queue_block(engine):
    with engine.begin() as conn:
        pipeline.create_job(conn, "transcribe", 1, scope_start_ms=BLOCK[0], scope_end_ms=BLOCK[1],
                            is_heavy=0, checkpoint='{"live_block": true}')


def test_tc064_block_candidates_appear_while_recording(db):
    queue_block(db)
    run_until_idle(db)
    assert q(db, "SELECT job_type, status FROM jobs ORDER BY id") == [
        ("transcribe", "succeeded"), ("score_highlights", "succeeded")]
    auto = q(db, "SELECT id, start_ms, end_ms FROM clips WHERE origin = 'auto' ORDER BY start_ms")
    assert auto[0] == (50, 100_000, 130_000)  # di luar blok: tidak disentuh
    in_block = auto[1:]
    assert in_block and all(BLOCK[0] <= a and b <= BLOCK[1] for _, a, b in in_block)
    assert (51, 700_000, 730_000) not in in_block  # Kandidat lama di blok diganti (id bisa dipakai ulang)
    assert any(a <= 600_000 and b >= 603_000 for _, a, b in in_block)  # teriakan tertangkap
    windows = q(db, "SELECT min(start_ms), max(end_ms), count(*) FROM highlight_windows")
    assert windows == [(600_000, 900_000, 9)]  # hanya jendela 60 dtk penuh, grid 30 dtk


def test_block_scored_after_stop_is_skipped_quietly(db, home):
    queue_block(db)
    with db.begin() as conn:  # rekaman berhenti: segmen sudah digabung dan dihapus
        conn.execute(text("UPDATE source_streams SET status = 'processing'"))
    for seg in (home / "streams" / "1" / "segments").iterdir():
        seg.unlink()
    with db.begin() as conn:  # transkripsi blok sudah selesai sebelum berhenti
        conn.execute(text("DELETE FROM jobs"))
        pipeline.create_job(conn, "score_highlights", 1, scope_start_ms=BLOCK[0],
                            scope_end_ms=BLOCK[1], is_heavy=0, checkpoint='{"phase": "live_block"}')
    run_until_idle(db)
    assert q(db, "SELECT status FROM jobs") == [("succeeded",)]
    assert q(db, "SELECT id FROM clips ORDER BY id") == [(50,), (51,)]


def test_tc064_full_pipeline_after_stop_reuses_block_work(db):
    queue_block(db)
    run_until_idle(db)
    block_chunks = q(db, "SELECT id, start_ms, end_ms FROM transcription_chunks WHERE status = 'done'")
    assert block_chunks and all(BLOCK[0] <= a and b <= BLOCK[1] + 2_000 for _, a, b in block_chunks)
    with db.begin() as conn:  # rekaman berhenti: source.mp4 tersedia, pipeline penuh mulai
        conn.execute(text("DELETE FROM jobs"))
        conn.execute(text("UPDATE source_streams SET status = 'processing', video_path = :v, "
                          "duration_ms = 1500000"), {"v": str(AUDIO)})
        pipeline.create_job(conn, "score_highlights", 1, checkpoint='{"phase": "preselect"}')
    run_until_idle(db)
    assert [s for _, s in q(db, "SELECT job_type, status FROM jobs ORDER BY id")] == ["succeeded"] * 3
    # Jendela dihitung ulang untuk seluruh durasi, cache LLM jendela blok tetap.
    assert q(db, "SELECT max(end_ms) FROM highlight_windows")[0][0] == 1_500_000
    assert q(db, "SELECT count(*) FROM highlight_windows WHERE start_ms >= :a AND end_ms <= :b "
                 "AND llm_status = 'done'", a=BLOCK[0], b=BLOCK[1])[0][0] == 9
    # Audio blok tidak dikirim ulang: tidak ada potongan baru yang mulai di dalam blok.
    new_in_block = q(db, "SELECT count(*) FROM transcription_chunks WHERE id NOT IN ("
                         + ",".join(str(i) for i, _, _ in block_chunks) + ") "
                         "AND start_ms >= :a AND start_ms < :b", a=BLOCK[0], b=BLOCK[1])
    assert new_in_block[0][0] == 0


def test_record_live_queues_each_finished_block_once(db):
    from klipin.worker.handlers.record_live import enqueue_live_blocks
    from klipin.worker.loop import claim

    with db.begin() as conn:
        pipeline.create_job(conn, "record_live", 1)
    ctx = claim(db, heavy=True)
    assert enqueue_live_blocks(ctx, 12 * 60_000, 0) == 2
    assert enqueue_live_blocks(ctx, 12 * 60_000, 2) == 2  # lanjut dari checkpoint: tidak ganda
    rows = q(db, "SELECT job_type, scope_start_ms, scope_end_ms, is_heavy, "
                 "json_extract(checkpoint, '$.live_block') FROM jobs WHERE id <> :i ORDER BY id",
             i=ctx.id)
    assert rows == [("transcribe", 0, 300_000, 0, 1), ("transcribe", 300_000, 600_000, 0, 1)]
