"""T-063: perintah dev `klipin qa-sheet <clip_id>` menghasilkan kontak sheet & pratinjau 360x640 (TC-068, TC-069)."""

from pathlib import Path

from sqlalchemy import text

from klipin.__main__ import main
from klipin.media.probe import probe_video
from klipin.qa_sheet import collect_qa_timestamps_ms, generate_qa_sheets
from klipin.worker.loop import claim, run_job

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
PODCAST = FIXTURES / "podcast_two_faces_30s.mp4"


def _seed_podcast_clips(engine):
    with engine.begin() as conn:
        podcast_preset = conn.execute(
            text("SELECT id FROM layout_presets WHERE code = 'podcast'")
        ).scalar_one()
        conn.execute(
            text("INSERT INTO channels (id, platform, external_id, name) VALUES (1, 'youtube', 'UC1', 'Ch')")
        )
        conn.execute(
            text(
                "INSERT INTO source_streams (id, channel_id, source_type, platform, source_url, "
                "title, status, video_path, video_width, video_height, duration_ms, detected_language) "
                "VALUES (1, 1, 'vod_url', 'youtube', 'https://youtu.be/x', 'Podcast', 'ready', "
                ":v, 960, 540, 30000, 'id')"
            ),
            {"v": str(PODCAST)},
        )
        conn.execute(
            text(
                "INSERT INTO transcription_chunks (id, source_stream_id, chunk_index, start_ms, end_ms, status) "
                "VALUES (1, 1, 0, 0, 30000, 'done')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO transcript_segments (id, source_stream_id, chunk_id, start_ms, end_ms, speaker, text) "
                "VALUES "
                "(1, 1, 1, 1000, 3500, 'S1', 'halo dunia'), "
                "(2, 1, 1, 4000, 6500, 'S2', 'ganti pembicara')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO transcript_words (source_stream_id, segment_id, start_ms, end_ms, word, confidence) VALUES "
                "(1, 1, 1000, 1800, 'halo', 0.95), "
                "(1, 1, 2000, 3200, 'dunia', 0.95), "
                "(1, 2, 4000, 4800, 'ganti', 0.95), "
                "(1, 2, 5000, 6200, 'pembicara', 0.95)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO clips (id, source_stream_id, origin, status, start_ms, end_ms, score, "
                "layout_preset_id, subtitle_style_id, title) VALUES "
                "(1, 1, 'auto', 'approved', 0, 15000, 90, :p, 1, 'Rendered Clip'), "
                "(2, 1, 'auto', 'approved', 0, 15000, 80, :p, 1, 'Unrendered Clip')"
            ),
            {"p": podcast_preset},
        )
        conn.execute(
            text(
                "INSERT INTO jobs (job_type, source_stream_id, clip_id, purpose, is_heavy) "
                "VALUES ('render', 1, 1, 'final', 1)"
            )
        )


def test_tc068_qa_sheet_generates_contact_sheet_and_mobile_360x640(api, engine, home, capsys):
    _seed_podcast_clips(engine)
    ctx = claim(engine, heavy=True)
    assert ctx is not None
    run_job(ctx)

    # Verifikasi timestamps memuat frame 1 fps + +-100 ms sekitar pergantian subtitle & crop podcast.
    with engine.connect() as conn:
        clip = dict(conn.execute(text("SELECT * FROM clips WHERE id = 1")).mappings().one())
        style = dict(
            conn.execute(
                text("SELECT * FROM subtitle_styles WHERE id = :id"), {"id": clip["subtitle_style_id"]}
            ).mappings().one()
        )
        preset = dict(
            conn.execute(
                text("SELECT * FROM layout_presets WHERE id = :id"), {"id": clip["layout_preset_id"]}
            ).mappings().one()
        )
        timestamps_ms, _ = collect_qa_timestamps_ms(conn, clip, style, preset)

    # 1 fps (0, 1000, 2000, ..., 14000) dan +-100 ms sekitar awal/akhir baris subtitle (1000..3200, 4000..6200) & pergantian S2 di 4000 ms
    for expected in (900, 1100, 3100, 3300, 3900, 4100, 6100, 6300, 8000):
        assert any(abs(ts - expected) <= 40 for ts in timestamps_ms), f"missing ~{expected}ms in {timestamps_ms}"

    # Jalankan langsung via CLI `klipin qa-sheet 1`
    rc = main(["qa-sheet", "1"])
    captured = capsys.readouterr()
    assert rc == 0
    assert "Kontak sheet:" in captured.out
    assert "360x640" in captured.out

    qa_dir = home / "qa"
    sheet_png = qa_dir / "clip_1_contact_sheet.png"
    mobile_png = qa_dir / "clip_1_mobile_360x640.png"
    assert sheet_png.is_file() and sheet_png.stat().st_size > 1000
    assert mobile_png.is_file() and mobile_png.stat().st_size > 1000

    mobile_info = probe_video(mobile_png)
    assert (mobile_info.width, mobile_info.height) == (360, 640)
    sheet_info = probe_video(sheet_png)
    assert sheet_info.width is not None and sheet_info.width > 360
    assert sheet_info.height is not None and sheet_info.height >= 480

    # Hasil return function sama dengan path CLI
    res = generate_qa_sheets(engine, home, 1)
    assert res.contact_sheet_path == sheet_png
    assert res.mobile_path == mobile_png


def test_tc069_qa_sheet_rejects_unrendered_clip_with_clear_error(api, engine, home, capsys):
    _seed_podcast_clips(engine)
    rc = main(["qa-sheet", "2"])
    captured = capsys.readouterr()
    assert rc == 1
    assert "belum dirender" in captured.err.lower()
    assert not (home / "qa").exists()

    rc_missing = main(["qa-sheet", "999"])
    captured_missing = capsys.readouterr()
    assert rc_missing == 1
    assert "tidak ditemukan" in captured_missing.err.lower()
