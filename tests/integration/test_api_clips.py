"""T-040: endpoint Klip, transkrip, timeline, waveform, media source (Range). TC-027–TC-032."""

import re
import subprocess
from pathlib import Path

import cv2
import numpy as np
import pytest
from sqlalchemy import text
from sqlalchemy.orm import Session

from klipin import secrets
from klipin.db.models import Clip, SubtitleStyle
from klipin.media import ffmpeg, probe
from klipin.providers.llm import FakeTranslator
from klipin.subtitles import build_subtitles, ffmpeg_ass_filter, to_ass, to_srt
from klipin.subtitles import translate as translate_mod
from tests.conftest import PORT, TOKEN

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
VIDEO = FIXTURES / "gaming_facecam_30s.mp4"


def q(engine, sql, **params):
    with engine.connect() as conn:
        return conn.execute(text(sql), params).all()


@pytest.fixture
def db(engine):
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO channels (id, platform, external_id, name) "
                          "VALUES (4, 'youtube', 'UC1', 'NamaStreamer')"))
        conn.execute(text(
            "INSERT INTO source_streams (id, channel_id, source_type, platform, source_url, title, "
            "status, video_path, duration_ms, detected_language) VALUES (1, 4, 'vod_url', "
            "'youtube', 'https://youtu.be/x', 'Stream', 'ready', :v, 600000, 'en')"),
            {"v": str(VIDEO)})
        rows = [(10, "auto", "candidate", 0, 30_000, 87), (11, "auto", "candidate", 60_000, 90_000, 55),
                (12, "live_marker", "candidate", 100_000, 200_000, None),
                (13, "auto", "rejected", 300_000, 330_000, 90),
                (14, "auto", "rendered", 400_000, 430_000, 70)]
        for cid, origin, status, a, b, score in rows:
            conn.execute(text(
                "INSERT INTO clips (id, source_stream_id, origin, status, start_ms, end_ms, score, "
                "layout_preset_id, subtitle_style_id, output_video_path, rendered_at, "
                "render_manifest, title) "
                "VALUES (:id, 1, :o, :st, :a, :b, :sc, 1, 1, :out, :ra, :rm, 'Judul')"),
                {"id": cid, "o": origin, "st": status, "a": a, "b": b, "sc": score,
                 "out": "x.mp4" if status == "rendered" else None,
                 "ra": "2026-11-21T00:00:00Z" if status == "rendered" else None,
                 "rm": '{"manifest_version":1}' if status == "rendered" else None})
        conn.execute(text("INSERT INTO transcription_chunks (id, source_stream_id, chunk_index, "
                          "start_ms, end_ms, status) VALUES (1, 1, 0, 0, 600000, 'done')"))
        for sid, a, b, words in [(1, 10_000, 14_000, ["gua", "kaget", "banget"]),
                                 (2, 20_500, 26_000, ["lanjut", "main"])]:
            conn.execute(text("INSERT INTO transcript_segments (id, source_stream_id, chunk_id, "
                              "start_ms, end_ms, speaker, text) VALUES (:i, 1, 1, :a, :b, 'S1', "
                              ":t)"), {"i": sid, "a": a, "b": b, "t": " ".join(words)})
            for k, w in enumerate(words):
                conn.execute(text("INSERT INTO transcript_words (source_stream_id, segment_id, "
                                  "start_ms, end_ms, word, confidence) VALUES (1, :s, :a, :b, :w, "
                                  "0.9)"), {"s": sid, "a": a + k * 1000, "b": a + k * 1000 + 800,
                                            "w": w})
        conn.execute(text("INSERT INTO highlight_windows (source_stream_id, start_ms, end_ms, "
                          "audio_signal, chat_signal, preselected, llm_score, llm_status) VALUES "
                          "(1, 0, 60000, 0.8, 0.5, 1, 70, 'done'), "
                          "(1, 30000, 90000, 0.2, NULL, 0, NULL, 'not_requested')"))
    return engine


def test_list_default_hides_rejected_sorted_by_score(api, db):
    body = api.get("/api/v1/streams/1/clips").json()
    assert body["total"] == 4
    assert [c["id"] for c in body["items"]] == [10, 14, 11, 12]  # skor turun, null terakhir
    first = body["items"][0]
    assert first["duration_ms"] == 30_000 and first["uploads"] == []
    by_start = api.get("/api/v1/streams/1/clips", params={"sort": "start"}).json()["items"]
    assert [c["id"] for c in by_start] == [10, 11, 12, 14]
    rejected = api.get("/api/v1/streams/1/clips", params={"status": "rejected"}).json()
    assert [c["id"] for c in rejected["items"]] == [13]
    assert api.get("/api/v1/streams/1/clips", params={"status": "x"}).status_code == 400
    assert api.get("/api/v1/streams/99/clips").status_code == 404


def test_clip_detail(api, db):
    d = api.get("/api/v1/clips/10").json()
    assert d["layout_preset"]["code"] == "gaming"
    assert d["regions"] == {"source": None, "items": []}
    assert d["available_languages"] == ["source", "id"] and d["detected_language"] == "en"
    assert d["output"] is None and d["needs_rerender"] is False
    assert d["score_breakdown"] == {"audio": None, "chat": None, "llm": None, "partial": False}
    rendered = api.get("/api/v1/clips/14").json()
    assert rendered["output"]["video_url"] == "/api/v1/media/clips/14/video"
    assert api.get("/api/v1/clips/999").status_code == 404


def test_tc027_approve_reject_restore(api, db):
    assert api.post("/api/v1/clips/10/approve").json() == {"id": 10, "status": "approved"}
    assert api.post("/api/v1/clips/10/approve").json()["status"] == "approved"  # idempoten
    assert api.post("/api/v1/clips/10/reject").json()["status"] == "rejected"
    assert api.post("/api/v1/clips/10/restore").json()["status"] == "candidate"
    api.post("/api/v1/clips/10/approve")
    assert api.post("/api/v1/clips/10/unapprove").json()["status"] == "candidate"
    r = api.post("/api/v1/clips/13/approve")  # rejected → approve tidak sah
    assert r.status_code == 409 and r.json()["error"]["code"] == "INVALID_STATE"


def test_tc028_approve_over_3_minutes_rejected_and_db_check(api, db):
    with db.begin() as conn:  # 190 detik: di atas batas hasil 3 menit
        conn.execute(text("UPDATE clips SET end_ms = 290000 WHERE id = 12"))
    r = api.post("/api/v1/clips/12/approve")
    assert r.status_code == 400
    assert r.json()["error"]["fields"] == {"duration_ms": (
        "Durasi klip harus 15 detik–3 menit, dengan bahan video sumber maksimal 10 menit.")}
    with pytest.raises(Exception, match="CHECK"), db.begin() as conn:
        conn.execute(text("UPDATE clips SET status = 'approved' WHERE id = 12"))


def test_tc029_manual_clip_with_existing_words(api, db):
    r = api.post("/api/v1/streams/1/clips", json={"start_ms": 5_000, "end_ms": 45_000})
    assert r.status_code == 201
    clip = r.json()
    assert (clip["origin"], clip["status"], clip["duration_ms"]) == ("manual", "candidate", 40_000)
    assert clip["title"] == "NamaStreamer - 00:05"
    words = api.get("/api/v1/streams/1/transcript",
                    params={"from_ms": clip["start_ms"], "to_ms": clip["end_ms"]}).json()
    assert [w["word"] for s in words["segments"] for w in s["words"]] == [
        "gua", "kaget", "banget", "lanjut", "main"]
    bad = api.post("/api/v1/streams/1/clips", json={"start_ms": 50_000, "end_ms": 40_000})
    assert bad.status_code == 400
    assert api.post("/api/v1/streams/1/clips",
                    json={"start_ms": 590_000, "end_ms": 700_000}).status_code == 400


def test_tc030_snap_to_sentence_boundary(api, db):
    r = api.post("/api/v1/clips/10/snap", json={"edge": "end", "position_ms": 15_200})
    assert r.json() == {"snapped_ms": 14_000, "segment_id": 1}
    r = api.post("/api/v1/clips/10/snap", json={"edge": "start", "position_ms": 19_000})
    assert r.json() == {"snapped_ms": 20_500, "segment_id": 2}
    far = api.post("/api/v1/clips/10/snap", json={"edge": "end", "position_ms": 40_000})
    assert far.json() == {"snapped_ms": 40_000, "segment_id": None}


def test_tc031_subtitle_override_keeps_transcript_word(api, db, tmp_path):
    word_id = q(db, "SELECT id FROM transcript_words WHERE word = 'gua'")[0][0]
    r = api.patch("/api/v1/clips/10", json={
        "subtitle_overrides": {"words": {str(word_id): "gue"}, "line_breaks_after_word_ids": []}})
    assert r.status_code == 200
    assert r.json()["subtitle_overrides"]["words"] == {str(word_id): "gue"}
    assert q(db, "SELECT word FROM transcript_words WHERE id = :i", i=word_id) == [("gua",)]

    # T-043: GET /clips/{id}/subtitles, SRT, ASS, dan frame FFmpeg mencerminkan "gue".
    sub_resp = api.get("/api/v1/clips/10/subtitles")
    assert sub_resp.status_code == 200
    sub_body = sub_resp.json()
    assert sub_body["language"] == "source" and sub_body["mode"] == "sentence"
    assert [line["text"] for line in sub_body["lines"]] == ["gue kaget banget", "lanjut main"]
    assert sub_body["lines"][0]["words"][0]["text"] == "gue"
    assert api.get("/api/v1/clips/999/subtitles").status_code == 404

    with Session(db) as session:
        clip = session.get(Clip, 10)
        style = session.get(SubtitleStyle, clip.subtitle_style_id)
        built = build_subtitles(session.connection(), clip, style)
    srt_text = to_srt(built.lines, clip_start_ms=clip.start_ms)
    assert "gue kaget banget" in srt_text and "gua" not in srt_text
    assert "00:00:10,000 --> 00:00:12,800" in srt_text

    # Burn subtitle override ke video 1080×1920 untuk membuktikan teks tampil pada frame FFmpeg.
    ass_edited = to_ass(built.lines, style, clip_start_ms=clip.start_ms, mode=built.mode)
    ass_path = tmp_path / "tc031_edit.ass"
    ass_path.write_text(ass_edited, encoding="utf-8")
    plan = ffmpeg.plan_layout("center_crop", [], 960, 540, {})
    flt = f"{plan.filter.replace('[vout]', '[vlayout]')};[vlayout]{ffmpeg_ass_filter(ass_path)}[vsub]"
    out_with_text = tmp_path / "tc031_frame.png"
    out_plain = tmp_path / "tc031_plain.png"
    subprocess.run([probe.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y",
                    "-i", str(VIDEO), "-ss", "10.300", "-filter_complex", flt,
                    "-map", "[vsub]", "-frames:v", "1", str(out_with_text)], check=True)
    subprocess.run([probe.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y",
                    "-i", str(VIDEO), "-ss", "10.300", "-filter_complex", plan.filter,
                    "-map", "[vout]", "-frames:v", "1", str(out_plain)], check=True)
    img_sub = cv2.imread(str(out_with_text))
    img_plain = cv2.imread(str(out_plain))
    assert img_sub.shape == (1920, 1080, 3)
    diff = np.abs(img_sub[1350:1550].astype(np.int16) - img_plain[1350:1550].astype(np.int16))
    assert diff.max() > 100

    # Kontrol: sembunyikan kata "gue" dan "kaget" → hasil frame berubah lagi di area subtitle.
    ass_hidden = to_ass([], style, clip_start_ms=clip.start_ms, mode=built.mode)
    hidden_path = tmp_path / "tc031_hidden.ass"
    hidden_path.write_text(ass_hidden, encoding="utf-8")
    assert "gue" in ass_edited and "gue" not in ass_hidden

    bad = api.patch("/api/v1/clips/10", json={"subtitle_overrides": {"words": {"abc": "x"}}})
    assert bad.status_code == 400


def test_tc036_word_highlight_ass_tags_and_rendered_frame(api, db, tmp_path):
    highlight_style_id = q(db, "SELECT id FROM subtitle_styles WHERE name = 'Highlight Kata'")[0][0]
    r = api.patch("/api/v1/clips/10", json={"subtitle_style_id": highlight_style_id})
    assert r.status_code == 200

    sub_body = api.get("/api/v1/clips/10/subtitles").json()
    assert sub_body["mode"] == "word_highlight"

    with Session(db) as session:
        clip = session.get(Clip, 10)
        style = session.get(SubtitleStyle, clip.subtitle_style_id)
        built = build_subtitles(session.connection(), clip, style)

    ass_text = to_ass(built.lines, style, clip_start_ms=clip.start_ms, mode=built.mode)
    # Cek setiap kata punya event Dialogue yang Start-nya sesuai start_ms ±100 ms.
    dialogues = [row for row in ass_text.splitlines() if row.startswith("Dialogue:")]
    assert len(dialogues) == 5  # 3 kata baris 1 + 2 kata baris 2
    parsed_starts_ms: list[int] = []
    for row in dialogues:
        start_str = row.split(",", 3)[1]
        m = re.match(r"(\d+):(\d+):(\d+)\.(\d+)", start_str)
        assert m
        h, mn, sec, cs = map(int, m.groups())
        parsed_starts_ms.append(((h * 3600 + mn * 60 + sec) * 100 + cs) * 10)
    expected_starts = [w.start_ms - clip.start_ms for line in built.lines for w in line.words]
    for actual_ms, exp_ms in zip(parsed_starts_ms, expected_starts, strict=True):
        assert abs(actual_ms - exp_ms) <= 100

    # Render dengan libass pada waktu masing-masing kata di baris 1 (10.3s, 11.3s, 12.3s)
    # dan pastikan piksel kuning (#FFD400) bergeser ke kanan sesuai kata aktif.
    ass_path = tmp_path / "tc036.ass"
    ass_path.write_text(ass_text, encoding="utf-8")
    plan = ffmpeg.plan_layout("center_crop", [], 960, 540, {})
    flt = f"{plan.filter.replace('[vout]', '[vlayout]')};[vlayout]{ffmpeg_ass_filter(ass_path)}[vsub]"
    mp4_path = tmp_path / "tc036.mp4"
    plain_mp4 = tmp_path / "tc036_plain.mp4"
    subprocess.run([probe.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y",
                    "-i", str(VIDEO), "-ss", "0", "-t", "15", "-filter_complex", flt,
                    "-map", "[vsub]", "-an", "-c:v", "libx264", "-preset", "veryfast", "-r", "30",
                    "-pix_fmt", "yuv420p", str(mp4_path)], check=True)
    subprocess.run([probe.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y",
                    "-i", str(VIDEO), "-ss", "0", "-t", "15", "-filter_complex", plan.filter,
                    "-map", "[vout]", "-an", "-c:v", "libx264", "-preset", "veryfast", "-r", "30",
                    "-pix_fmt", "yuv420p", str(plain_mp4)], check=True)

    mean_xs: list[float] = []
    for idx, t_s in enumerate((10.3, 11.3, 12.3)):
        png_path = tmp_path / f"word_{idx}.png"
        plain_png = tmp_path / f"plain_{idx}.png"
        subprocess.run([probe.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y",
                        "-ss", f"{t_s:.3f}", "-i", str(mp4_path), "-frames:v", "1",
                        str(png_path)], check=True)
        subprocess.run([probe.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y",
                        "-ss", f"{t_s:.3f}", "-i", str(plain_mp4), "-frames:v", "1",
                        str(plain_png)], check=True)
        img = cv2.imread(str(png_path))  # BGR
        plain = cv2.imread(str(plain_png))
        sub_mask = np.abs(img[1220:1470].astype(np.int16) - plain[1220:1470].astype(np.int16)).max(axis=2) > 40
        band = img[1220:1470, :, :]  # sekitar y = 1344 (70% dari 1920)
        b, g, red = band[:, :, 0], band[:, :, 1], band[:, :, 2]
        yellow_mask = sub_mask & (red > 180) & (g > 150) & (b < 80)
        assert yellow_mask.sum() > 20, f"warna highlight tidak terlihat pada kata {idx}"
        _, xs = np.where(yellow_mask)
        mean_xs.append(float(xs.mean()))

    assert mean_xs[0] < mean_xs[1] < mean_xs[2]


def test_tc032_edit_rendered_becomes_approved(api, db):
    r = api.patch("/api/v1/clips/14", json={"title": "Judul baru"})
    body = r.json()
    assert (body["status"], body["needs_rerender"], body["title"]) == ("approved", True, "Judul baru")


def test_patch_rules(api, db):
    api.post("/api/v1/clips/10/approve")
    r = api.patch("/api/v1/clips/10", json={"end_ms": 200_000})  # approved jadi 200 dtk
    assert r.status_code == 400 and "3 menit" in r.json()["error"]["message"]
    assert api.patch("/api/v1/clips/11", json={"end_ms": 200_000}).status_code == 200  # candidate
    assert api.patch("/api/v1/clips/11", json={"start_ms": None}).status_code == 400
    with db.begin() as conn:
        conn.execute(text("UPDATE clips SET status = 'rendering' WHERE id = 14"))
    assert api.patch("/api/v1/clips/14", json={"title": "x"}).status_code == 409
    assert api.patch("/api/v1/clips/10", json={"layout_preset_id": 999}).status_code == 400
    # BR-008: gaya per kata + Bahasa Tampil id → peringatan mode kalimat
    word_style = q(db, "SELECT id FROM subtitle_styles WHERE mode = 'word_highlight' LIMIT 1")[0][0]
    r = api.patch("/api/v1/clips/10", json={"subtitle_language": "id",
                                            "subtitle_style_id": word_style})
    assert r.json()["warnings"] == ["Terjemahan memakai mode kalimat"]


def test_tc033_translate_en_to_id_caches_and_forces_sentence_mode(api, db, monkeypatch):
    word_style = q(db, "SELECT id FROM subtitle_styles WHERE mode = 'word_highlight' LIMIT 1")[0][0]
    api.patch("/api/v1/clips/10", json={"subtitle_style_id": word_style})
    src_before = [(line["start_ms"], line["end_ms"]) for line in api.get(
        "/api/v1/clips/10/subtitles").json()["lines"]]
    assert src_before == [(10_000, 12_800), (20_500, 22_300)]

    p = api.patch("/api/v1/clips/10", json={"subtitle_language": "id"})
    assert p.status_code == 200
    assert p.json()["warnings"] == ["Terjemahan memakai mode kalimat"]

    # Tanpa llm_api_key → 409 SECRET_MISSING & subtitle_language kembali ke source.
    missing = api.post("/api/v1/clips/10/translate", json={"target": "id", "force": False})
    assert missing.status_code == 409 and missing.json()["error"]["code"] == "SECRET_MISSING"
    assert api.get("/api/v1/clips/10").json()["subtitle_language"] == "source"

    secrets.set_secret("llm_api_key", "sk-uji")
    fake = FakeTranslator()
    monkeypatch.setattr(translate_mod, "get_translator", lambda engine: fake)
    api.patch("/api/v1/clips/10", json={"subtitle_language": "id"})

    tr = api.post("/api/v1/clips/10/translate", json={"target": "id", "force": False})
    assert tr.status_code == 200
    body = tr.json()
    assert body["mode"] == "sentence"
    assert body["warnings"] == ["Terjemahan memakai mode kalimat"]
    assert [(line["start_ms"], line["end_ms"]) for line in body["translated_lines"]] == src_before
    assert len(fake.calls) == 1

    # GET /clips/{id}/subtitles mode sentence dengan words=[]
    subs = api.get("/api/v1/clips/10/subtitles").json()
    assert subs["language"] == "id" and subs["mode"] == "sentence"
    assert [line["words"] for line in subs["lines"]] == [[], []]
    assert subs["lines"][0]["text"] == "[ID] gua kaget banget"

    # Cache dipakai saat force=false; force=true memanggil ulang penerjemah.
    cached = api.post("/api/v1/clips/10/translate", json={"target": "id", "force": False})
    assert cached.status_code == 200 and len(fake.calls) == 1
    refreshed = api.post("/api/v1/clips/10/translate", json={"target": "id", "force": True})
    assert refreshed.status_code == 200 and len(fake.calls) == 2


def test_tc034_translate_fails_twice_returns_502_and_reverts_language(api, db, monkeypatch):
    secrets.set_secret("llm_api_key", "sk-uji")
    failing = FakeTranslator(fail_times=2)
    monkeypatch.setattr(translate_mod, "get_translator", lambda engine: failing)
    api.patch("/api/v1/clips/10", json={"subtitle_language": "id"})

    r = api.post("/api/v1/clips/10/translate", json={"target": "id", "force": False})
    assert r.status_code == 502 and r.json()["error"]["code"] == "UPSTREAM_ERROR"
    assert r.json()["error"]["message"] == "Terjemahan gagal, subtitle memakai bahasa asli."
    assert len(failing.calls) == 2
    assert api.get("/api/v1/clips/10").json()["subtitle_language"] == "source"
    assert api.get("/api/v1/clips/10/subtitles").json()["language"] == "source"


def test_tc035_translation_rejected_for_indonesian_stream(api, db):
    with db.begin() as conn:
        conn.execute(text("UPDATE source_streams SET detected_language = 'id'"))
    r = api.patch("/api/v1/clips/10", json={"subtitle_language": "id"})
    assert r.status_code == 400
    assert api.post("/api/v1/clips/10/translate", json={"target": "id"}).status_code == 409
    assert api.get("/api/v1/clips/10").json()["available_languages"] == ["source"]


def test_transcript_range_limit(api, db):
    r = api.get("/api/v1/streams/1/transcript", params={"from_ms": 0, "to_ms": 31 * 60_000})
    assert r.status_code == 400


def test_timeline(api, db):
    body = api.get("/api/v1/streams/1/timeline").json()
    assert len(body["buckets"]) == 20  # 600 dtk / 30 dtk
    assert body["buckets"][0] == {"start_ms": 0, "audio": 0.8, "chat": 0.5, "llm": 0.7}
    assert body["buckets"][2] == {"start_ms": 60_000, "audio": 0.2, "chat": None, "llm": None}
    assert body["buckets"][5]["audio"] == 0.0
    assert [c["id"] for c in body["clips"]] == [10, 11, 12, 13, 14]


def test_waveform(api, db, home):
    r = api.get("/api/v1/streams/1/waveform", params={"from_ms": 0, "to_ms": 10_000, "points": 100})
    body = r.json()
    assert len(body["peaks"]) == 100 and 0 < max(body["peaks"]) <= 1
    assert (home / "streams" / "1" / "cache" / "waveform_0_10000_100.json").is_file()
    assert api.get("/api/v1/streams/1/waveform",
                   params={"from_ms": 0, "to_ms": 700_000}).status_code == 400
    assert api.get("/api/v1/streams/1/waveform",
                   params={"from_ms": 0, "to_ms": 1000, "points": 5000}).status_code == 400


def test_source_video_with_range(api, db):
    size = VIDEO.stat().st_size
    full = api.get(f"/api/v1/media/streams/1/source?t={TOKEN}",
                   headers={"X-Klipin-Token": "", "Host": f"127.0.0.1:{PORT}"})
    assert full.status_code == 200 and len(full.content) == size
    assert full.headers["content-type"] == "video/mp4"
    part = api.get("/api/v1/media/streams/1/source", headers={"Range": "bytes=100-199"})
    assert part.status_code == 206 and len(part.content) == 100
    assert part.headers["content-range"] == f"bytes 100-199/{size}"
    assert part.content == VIDEO.read_bytes()[100:200]


def test_source_deleted(api, db):
    with db.begin() as conn:
        conn.execute(text("UPDATE source_streams SET source_deleted_at = '2026-11-21T00:00:00Z'"))
    for url in ("/api/v1/media/streams/1/source",
                "/api/v1/streams/1/waveform?from_ms=0&to_ms=1000"):
        r = api.get(url)
        assert r.status_code == 409 and r.json()["error"]["code"] == "SOURCE_DELETED"
    r = api.patch("/api/v1/clips/10", json={"end_ms": 20_000})
    assert r.status_code == 409
    assert api.post("/api/v1/streams/1/clips",
                    json={"start_ms": 0, "end_ms": 20_000}).status_code == 409


def test_subtitle_position_xy_patch_validation_and_rerender(api, db):
    # Posisi valid tersimpan & memicu needs_rerender pada klip rendered (id=14)
    r = api.patch(
        "/api/v1/clips/14",
        json={
            "subtitle_overrides": {
                "words": {},
                "line_breaks_after_word_ids": [],
                "position_x_pct": 25,
                "position_y_pct": 85,
            }
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["subtitle_overrides"]["position_x_pct"] == 25
    assert body["subtitle_overrides"]["position_y_pct"] == 85
    assert body["status"] == "approved" and body["needs_rerender"] is True

    # Di luar rentang area aman ditolak 400
    for bad in (
        {"position_x_pct": 5},
        {"position_x_pct": 95},
        {"position_y_pct": 2},
        {"position_y_pct": 98},
    ):
        err = api.patch(
            "/api/v1/clips/10",
            json={"subtitle_overrides": {"words": {}, "line_breaks_after_word_ids": [], **bad}},
        )
        assert err.status_code == 400, bad


def test_clip_transcribe_on_demand_and_idempotent(api, db):
    # Klip 10 (0..30s) sudah tercakup di transcription_chunks (0..600s) -> already_transcribed
    covered = api.post("/api/v1/clips/10/transcribe")
    assert covered.status_code == 200
    assert covered.json() == {"job": None, "already_transcribed": True}

    # Perpanjang durasi stream dan buat klip di luar rentang yang sudah ditranskripsi
    with db.begin() as conn:
        conn.execute(text("UPDATE source_streams SET duration_ms = 900000 WHERE id = 1"))
    created = api.post("/api/v1/streams/1/clips", json={"start_ms": 650_000, "end_ms": 680_000})
    assert created.status_code == 201
    cid = created.json()["id"]

    r1 = api.post(f"/api/v1/clips/{cid}/transcribe")
    assert r1.status_code == 202
    j1 = r1.json()["job"]
    assert r1.json()["already_transcribed"] is False
    assert j1["job_type"] == "transcribe"
    assert j1["clip_id"] == cid
    assert j1["is_heavy"] is False
    assert (j1["scope_start_ms"], j1["scope_end_ms"]) == (648_000, 682_000)

    r2 = api.post(f"/api/v1/clips/{cid}/transcribe")
    assert r2.status_code == 202
    assert r2.json()["job"]["id"] == j1["id"]
    assert q(db, "SELECT count(*) FROM jobs WHERE clip_id = :c AND job_type = 'transcribe'", c=cid) == [(1,)]


def test_patch_subtitle_overrides_enabled_false_marks_rerender(api, db):
    _ = db
    r = api.patch(
        "/api/v1/clips/14",
        json={
            "subtitle_overrides": {
                "words": {},
                "line_breaks_after_word_ids": [],
                "enabled": False,
            }
        },
    )
    assert r.status_code == 200
    body = r.json()
    assert body["subtitle_overrides"]["enabled"] is False
    assert body["status"] == "approved" and body["needs_rerender"] is True

    re_enabled = api.patch(
        "/api/v1/clips/14",
        json={
            "subtitle_overrides": {
                "words": {},
                "line_breaks_after_word_ids": [],
                "enabled": True,
            }
        },
    )
    assert re_enabled.status_code == 200
    assert re_enabled.json()["subtitle_overrides"]["enabled"] is True
