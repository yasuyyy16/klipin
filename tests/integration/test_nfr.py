"""T-059: verifikasi kebutuhan non-fungsional NFR-001, NFR-003, NFR-008, NFR-009, NFR-010."""

import os
import sqlite3
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import text

from klipin import secrets
from klipin.config import ROOT_DIR
from klipin.db.backup import backup_dir, daily_backup
from klipin.highlight import audio_signal
from klipin.providers.transcriber import FakeTranscriber
from klipin.providers.transcriber.base import TranscriberAuthError
from klipin.worker.handlers import detect_layout, score_highlights, transcribe
from klipin.worker.loop import claim, run_job
from klipin.worker.pipeline import create_job

FIXTURES = ROOT_DIR / "tests" / "fixtures"
VIDEO_30S = FIXTURES / "gaming_facecam_30s.mp4"
AUDIO_25MIN = FIXTURES / "audio_25min_scream_at_10.flac"


def _relative_luminance(hex_color: str) -> float:
    h = hex_color.lstrip("#")
    r, g, b = (int(h[i : i + 2], 16) / 255.0 for i in (0, 2, 4))

    def _lin(c: float) -> float:
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(r) + 0.7152 * _lin(g) + 0.0722 * _lin(b)


def _contrast_ratio(fg: str, bg: str) -> float:
    l1 = _relative_luminance(fg)
    l2 = _relative_luminance(bg)
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


def test_nfr001_local_stages_projection_within_15_minutes(engine):
    # 1) Ukur Sinyal Audio nyata pada fixture FLAC 25 menit -> proyeksikan ke 3 jam (180 mnt).
    t0 = time.perf_counter()
    db_per_s = audio_signal.loudness_db_per_second(AUDIO_25MIN)
    sig = audio_signal.spike_signal(db_per_s)
    audio_25m_s = time.perf_counter() - t0
    assert len(sig) == 1500
    projected_audio_3h_s = audio_25m_s * (180.0 / 25.0)

    # 2) Ukur deteksi layout nyata pada sampel frame 30 detik (10 frame) -> proyeksi max 600 frame (3 jam).
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO source_streams (id, source_type, platform, source_url, title, status, "
                "video_path, duration_ms) VALUES (1, 'vod_url', 'youtube', 'https://youtu.be/nfr1', "
                "'NFR1', 'processing', :v, 30000)"
            ),
            {"v": str(VIDEO_30S)},
        )
        detect_id = create_job(conn, "detect_layout", 1)

    t1 = time.perf_counter()
    ctx = claim(engine, heavy=True)
    assert ctx is not None and ctx.id == detect_id
    run_job(ctx)
    detect_10_frames_s = time.perf_counter() - t1

    # detect_layout mengambil maks 600 frame untuk stream 3 jam (FR-006).
    projected_detect_600_s = detect_10_frames_s * (detect_layout.MAX_FRAMES / 10.0)
    total_projected_3h_s = projected_audio_3h_s + projected_detect_600_s

    print(
        f"[NFR-001] audio_25m={audio_25m_s:.3f}s (3h_proj={projected_audio_3h_s:.2f}s), "
        f"detect_10f={detect_10_frames_s:.3f}s (600f_proj={projected_detect_600_s:.2f}s), "
        f"total_3h_proj={total_projected_3h_s:.2f}s"
    )
    assert total_projected_3h_s <= 900.0  # <= 15 menit


def test_nfr003_200_clips_list_timeline_and_frame_under_2_seconds(api, engine):
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO source_streams (id, source_type, platform, source_url, title, status, "
                "video_path, duration_ms) VALUES (1, 'vod_url', 'youtube', 'https://youtu.be/nfr3', "
                "'Stream 200 Klip', 'ready', :v, 10800000)"
            ),
            {"v": str(VIDEO_30S)},
        )
        rows = [
            {
                "s": 1,
                "st": "candidate",
                "a": i * 30_000,
                "b": i * 30_000 + 25_000,
                "sc": (i * 17) % 101,
                "t": f"Klip #{i + 1}",
            }
            for i in range(200)
        ]
        conn.execute(
            text(
                "INSERT INTO clips (source_stream_id, origin, status, start_ms, end_ms, score, "
                "layout_preset_id, subtitle_style_id, title) "
                "VALUES (:s, 'auto', :st, :a, :b, :sc, 1, 1, :t)"
            ),
            rows,
        )

    t0 = time.perf_counter()
    r_list = api.get("/api/v1/streams/1/clips", params={"limit": 200})
    list_s = time.perf_counter() - t0
    assert r_list.status_code == 200
    assert r_list.json()["total"] == 200

    t1 = time.perf_counter()
    r_tl = api.get("/api/v1/streams/1/timeline", params={"bucket_ms": 30_000})
    tl_s = time.perf_counter() - t1
    assert r_tl.status_code == 200

    t2 = time.perf_counter()
    r_frame = api.get("/api/v1/media/streams/1/frame", params={"t_ms": 5000, "w": 640})
    frame_s = time.perf_counter() - t2
    assert r_frame.status_code == 200 and len(r_frame.content) > 0

    print(f"[NFR-003 API] list_200={list_s:.3f}s, timeline={tl_s:.3f}s, frame={frame_s:.3f}s")
    assert list_s <= 2.0
    assert tl_s <= 2.0
    assert frame_s <= 2.0


def test_nfr008_wrong_transcriber_key_does_not_block_layout_or_audio_signal(
    engine, memory_keyring, monkeypatch,
):
    secrets.set_secret("transcriber_api_key", "invalid-wrong-key")
    monkeypatch.setattr(transcribe, "get_transcriber", lambda _eng: FakeTranscriber(api_key="invalid"))

    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO source_streams (id, source_type, platform, source_url, title, status, "
                "video_path, duration_ms) VALUES (1, 'vod_url', 'youtube', 'https://youtu.be/nfr8', "
                "'NFR8', 'processing', :v, 30000)"
            ),
            {"v": str(VIDEO_30S)},
        )
        tr_id = create_job(conn, "transcribe", 1)
        dl_id = create_job(conn, "detect_layout", 1)

    ctx_tr = claim(engine, heavy=True)
    assert ctx_tr is not None and ctx_tr.id == tr_id
    run_job(ctx_tr)

    ctx_dl = claim(engine, heavy=True)
    assert ctx_dl is not None and ctx_dl.id == dl_id
    run_job(ctx_dl)

    with engine.connect() as conn:
        tr_status = conn.execute(text("SELECT status FROM jobs WHERE id = :id"), {"id": tr_id}).scalar()
        dl_status = conn.execute(text("SELECT status FROM jobs WHERE id = :id"), {"id": dl_id}).scalar()
        preset_id = conn.execute(
            text("SELECT suggested_layout_preset_id FROM source_streams WHERE id = 1")
        ).scalar()
        # Saat transkripsi gagal, Sinyal Audio lokal pada stream tetap dapat dihitung.
        audio_vals = audio_signal.spike_signal(audio_signal.loudness_db_per_second(VIDEO_30S))
    assert tr_status == "failed"
    assert dl_status == "succeeded"
    assert preset_id is not None
    assert len(audio_vals) >= 20

    # Validasi juga jika LLM key salah saat score_highlights: skor parsial tetap selesai.
    secrets.set_secret("llm_api_key", "")
    with engine.begin() as conn:
        conn.execute(text("UPDATE source_streams SET status = 'processing' WHERE id = 1"))
        sc_id = create_job(conn, "score_highlights", 1)
    ctx_sc = claim(engine, heavy=True)
    assert ctx_sc is not None and ctx_sc.id == sc_id
    run_job(ctx_sc)
    with engine.connect() as conn:
        sc_status = conn.execute(text("SELECT status FROM jobs WHERE id = :id"), {"id": sc_id}).scalar()
    assert sc_status == "succeeded"
    assert score_highlights is not None and TranscriberAuthError is not None


def test_nfr009_design_token_wcag_aa_contrast():
    pairs = [
        ("text on bg", "#E8EAF0", "#0F1115", 4.5),
        ("text on surface", "#E8EAF0", "#181B21", 4.5),
        ("muted on bg", "#A0A6B4", "#0F1115", 4.5),
        ("muted on surface", "#A0A6B4", "#181B21", 4.5),
        ("white on primary-fill", "#FFFFFF", "#6642EB", 4.5),
        ("primary-ink on surface", "#A890FF", "#181B21", 4.5),
        ("primary-ink on surface-2", "#A890FF", "#222630", 4.5),
        ("bg on live", "#0F1115", "#FF3B5C", 4.5),
        ("bg on danger", "#0F1115", "#F25555", 4.5),
        ("success on bg", "#2FBF71", "#0F1115", 4.5),
        ("warning on bg", "#F2B233", "#0F1115", 4.5),
        ("danger on surface", "#F25555", "#181B21", 4.5),
    ]
    for label, fg, bg, minimum in pairs:
        ratio = _contrast_ratio(fg, bg)
        assert ratio >= minimum, f"{label}: {fg} vs {bg} = {ratio:.2f} < {minimum}"


def test_nfr010_daily_backup_creates_valid_snapshots_and_rotates_max_7(engine, home):
    base = datetime(2026, 11, 20, 9, 0, tzinfo=UTC)
    first_two: list[Path] = []
    for day_offset in range(9):
        day = base + timedelta(days=day_offset)
        p = daily_backup(home, now=day)
        assert p is not None and p.is_file()
        # Tanggal yang sama tidak membuat backup ganda.
        assert daily_backup(home, now=day + timedelta(hours=3)) is None
        if day_offset < 2:
            first_two.append(p)
        if day_offset == 1:
            assert len(list(backup_dir(home).glob("klipin-[0-9]*.db"))) == 2

    kept = sorted(backup_dir(home).glob("klipin-[0-9]*.db"))
    assert len(kept) == 7
    assert first_two[0] not in kept and first_two[1] not in kept
    for snap in kept:
        assert snap.stat().st_size > 0
        con = sqlite3.connect(snap)
        try:
            assert con.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
        finally:
            con.close()
    assert os.fspath(kept[-1]).endswith("klipin-20261128.db")
