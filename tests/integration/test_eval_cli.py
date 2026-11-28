"""`klipin eval` (keputusan #81): A/B transkripsi T-061 & laporan metrik T-062, mode fake."""

import json
from pathlib import Path

from sqlalchemy import text

from klipin.__main__ import main
from klipin.config import get_config

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
PODCAST = FIXTURES / "podcast_two_faces_30s.mp4"


def _seed(engine):
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO channels (id, platform, external_id, name) "
                          "VALUES (1, 'youtube', 'UC1', 'Ch')"))
        conn.execute(text(
            "INSERT INTO source_streams (id, channel_id, source_type, platform, source_url, "
            "title, status, video_path, video_width, video_height, duration_ms, "
            "detected_language) VALUES (1, 1, 'vod_url', 'youtube', 'https://youtu.be/x', "
            "'Podcast', 'ready', :v, 960, 540, 30000, 'id')"), {"v": str(PODCAST)})
        conn.execute(text("INSERT INTO transcription_chunks (id, source_stream_id, chunk_index, "
                          "start_ms, end_ms, status) VALUES (1, 1, 0, 0, 30000, 'done')"))
        conn.execute(text("INSERT INTO transcript_segments (id, source_stream_id, chunk_id, "
                          "start_ms, end_ms, speaker, text) VALUES "
                          "(1, 1, 1, 1000, 4000, 'S1', 'halo semua apa kabar')"))
        conn.execute(text(
            "INSERT INTO transcript_words (id, source_stream_id, segment_id, start_ms, end_ms, "
            "word, confidence) VALUES (11, 1, 1, 1000, 1500, 'halo', 0.9), "
            "(12, 1, 1, 1600, 2000, 'semua', 0.9), (13, 1, 1, 2100, 2500, 'apa', 0.9), "
            "(14, 1, 1, 2600, 3000, 'kabar', 0.9)"))
        gaming = conn.execute(text("SELECT id FROM layout_presets WHERE code = 'gaming'")).scalar()
        # 3 Kandidat otomatis: 2 disetujui, 1 ditolak; Klip 1 punya koreksi Region Cam & 1 kata diedit
        conn.execute(text(
            "INSERT INTO clips (id, source_stream_id, origin, status, start_ms, end_ms, score, "
            "layout_preset_id, subtitle_style_id, subtitle_overrides) VALUES "
            "(1, 1, 'auto', 'approved', 0, 20000, 90, :g, 2, :o), "
            "(2, 1, 'auto', 'approved', 5000, 25000, 80, :g, 2, NULL), "
            "(3, 1, 'auto', 'rejected', 10000, 30000, 70, :g, 2, NULL)"),
            {"g": gaming, "o": json.dumps({"words": {"12": "semuanya", "13": "apa"}})})
        conn.execute(text("INSERT INTO cam_regions (clip_id, role, x, y, w, h, confidence) "
                          "VALUES (1, 'cam', 0.1, 0.1, 0.2, 0.2, 1.0)"))


def test_eval_ab_flow_and_report(engine, home, memory_keyring, capsys):
    _seed(engine)
    for provider in ("deepgram", "assemblyai"):
        assert main(["eval", "transcribe", "1", "--start-ms", "0", "--provider", provider]) == 0
    folder = home / "eval" / "stream_1_0"
    assert (folder / "audio.flac").is_file()
    result = json.loads((folder / "deepgram.json").read_text(encoding="utf-8"))
    assert result["language"] == "id" and result["words"] and "elapsed_s" in result

    assert main(["eval", "reference", "1", "--start-ms", "0"]) == 0
    assert main(["eval", "reference", "1", "--start-ms", "0"]) == 1  # tidak menimpa tanpa --timpa
    ref = folder / "reference.txt"
    draft = ref.read_text(encoding="utf-8")
    first_word = result["words"][0]["word"]
    ref.write_text(draft.replace(f"] {first_word} ", "] salah ", 1), encoding="utf-8")

    assert main(["eval", "score", "1", "--start-ms", "0"]) == 0
    score = json.loads((folder / "score.json").read_text(encoding="utf-8"))
    dg = score["providers"]["deepgram"]
    assert dg["substitutions"] == 1 and dg["deletions"] == dg["insertions"] == 0
    assert 0 < dg["edit_pct"] < 5
    assert dg["speaker_accuracy_pct"] == 100.0 and dg["language_ok"] is True

    capsys.readouterr()
    assert main(["eval", "report", "1"]) == 0
    report_path = Path(capsys.readouterr().out.split("Laporan: ")[1].strip())
    report = report_path.read_text(encoding="utf-8")
    # 2 setuju, 1 tolak -> 66.7%
    assert "66.7% (2 setuju, 1 tolak, 0 belum dari 3)" in report
    assert "50.0% (1 dikoreksi dari 2)" in report  # Klip 1 punya Region Cam per Klip
    # Klip 1: 4 kata, 1 diedit ("apa" sama dengan aslinya); Klip 2 (5–25 dtk) tanpa kata
    assert "75.0% (1 dari 4 kata, 2 klip)" in report
    assert "| deepgram |" in report and "| assemblyai |" in report


def test_eval_transcribe_needs_confirmation_for_paid_api(engine, home, memory_keyring,
                                                         monkeypatch, capsys):
    _seed(engine)
    monkeypatch.setenv("KLIPIN_PROVIDERS", "real")
    get_config.cache_clear()
    rc = main(["eval", "transcribe", "1", "--start-ms", "0", "--provider", "deepgram"])
    assert rc == 1 and "--ya" in capsys.readouterr().err
    assert not (home / "eval").exists()


def test_eval_score_without_reference_fails(engine, home, memory_keyring, capsys):
    assert main(["eval", "score", "9", "--start-ms", "0"]) == 1
    assert "Transkrip acuan belum ada" in capsys.readouterr().err
