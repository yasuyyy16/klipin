"""FR-029: potong video utama di editor timeline (perhitungan, API, constraint, render)."""

from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from klipin import cuts
from klipin.subtitles.build import SubtitleLine, SubtitleWord
from klipin.worker.loop import claim, run_job
from tests.integration.test_media_layers import ff, peak, pixel
from tests.integration.test_render_handler import ffprobe_json, q, setup_stream  # noqa: F401

PARTS = [(0, 10_000), (40_000, 50_000)]


def put_edit(api, clip_id: int, parts, layers=()):
    return api.put(f"/api/v1/clips/{clip_id}/edit", json={
        "segments": [{"start_ms": a, "end_ms": b} for a, b in parts],
        "layers": list(layers), "source_volume_pct": 100})


@pytest.fixture
def colored(setup_stream, tmp_path):  # noqa: F811
    """Sumber 60 dtk: merah 0–20, hijau 20–40 (satu-satunya bagian bersuara), biru 40–60."""
    db, _ = setup_stream
    video = tmp_path / "warna.mp4"
    colors = [a for c in ("red", "green", "blue")
              for a in ("-f", "lavfi", "-i", f"color=c={c}:s=960x540:r=30:d=20")]
    ff(*colors, "-f", "lavfi", "-i", "sine=frequency=600:duration=60", "-filter_complex",
       "[0:v][1:v][2:v]concat=n=3:v=1[v];[3:a]volume=enable='not(between(t,20,40))':volume=0[a]",
       "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt",
       "yuv420p", "-c:a", "aac", str(video))
    with db.begin() as conn:
        conn.execute(text("UPDATE source_streams SET video_path = :v"), {"v": str(video)})
        conn.execute(text("UPDATE clips SET start_ms = 0, end_ms = 50000 WHERE id = 3"))
        conn.execute(text("DELETE FROM transcript_words"))
        conn.execute(text("DELETE FROM transcript_segments"))
        for sid, at, word in ((1, 1_000, "awal"), (2, 25_000, "dibuang"), (3, 45_000, "akhir")):
            conn.execute(text(
                "INSERT INTO transcript_segments (id, source_stream_id, chunk_id, start_ms, "
                "end_ms, speaker, text) VALUES (:i, 1, 1, :a, :b, 'S1', :w)"),
                {"i": sid, "a": at, "b": at + 1_000, "w": word})
            conn.execute(text(
                "INSERT INTO transcript_words (source_stream_id, segment_id, start_ms, end_ms, "
                "word, confidence) VALUES (1, :i, :a, :b, :w, 0.9)"),
                {"i": sid, "a": at, "b": at + 1_000, "w": word})
    return db


def test_time_mapping_and_window():
    assert cuts.total_ms(PARTS) == 20_000
    assert [cuts.to_output(PARTS, t) for t in (0, 5_000, 25_000, 40_000, 45_000, 99_000)] == [
        0, 5_000, 10_000, 10_000, 15_000, 20_000]
    assert cuts.window(PARTS, 8_000, 13_000) == [(8_000, 10_000), (40_000, 43_000)]
    assert cuts.merge([(0, 5_000), (5_000, 9_000)]) == [(0, 9_000)]


@pytest.mark.parametrize(("start", "end", "expected"), [
    (2_000, 50_000, [(2_000, 10_000), (40_000, 50_000)]),
    (0, 55_000, [(0, 10_000), (40_000, 55_000)]),  # dilebarkan: bagian ujung mengikuti
    (20_000, 48_000, [(40_000, 48_000)]),  # awal baru jatuh di bagian yang sudah dibuang
    (20_000, 30_000, [(20_000, 30_000)]),
])
def test_refit_after_trim(start, end, expected):
    assert cuts.refit(PARTS, start, end) == expected


@pytest.mark.parametrize("parts", [
    [], [(0, 100)], [(0, 5_000), (4_000, 9_000)], [(5_000, 9_000), (0, 6_000)]])
def test_check_rejects_invalid_parts(parts):
    assert cuts.check(parts)


REORDERED = [(40_000, 50_000), (0, 10_000)]  # biru dulu, lalu merah


def test_reordered_parts_mapping():
    assert cuts.check(REORDERED) is None  # susun ulang boleh, asal sumber tidak dipakai dua kali
    assert cuts.bounds(REORDERED) == (0, 50_000)
    assert [cuts.to_output(REORDERED, s) for s in (45_000, 0, 5_000, 25_000, 55_000)] == [
        5_000, 10_000, 15_000, 0, 20_000]  # 25 dtk (terbuang) menempel ke awal potongan 40 dtk
    assert cuts.window(REORDERED, 8_000, 12_000) == [(48_000, 50_000), (0, 2_000)]
    # bersambung di sumber tapi terbalik urutannya: tidak digabung
    assert cuts.merge([(5_000, 9_000), (0, 5_000)]) == [(5_000, 9_000), (0, 5_000)]
    assert cuts.merge([(5_000, 9_000), (9_000, 12_000)]) == [(5_000, 12_000)]
    # trimmer melebarkan potongan yang memuat ujung sumber, di mana pun urutannya
    assert cuts.refit(REORDERED, 0, 55_000) == [(40_000, 55_000), (0, 10_000)]
    assert cuts.refit(REORDERED, 2_000, 50_000) == [(40_000, 50_000), (2_000, 10_000)]


def test_remap_lines_splits_line_across_reordered_parts():
    words = [SubtitleWord(1, "satu", 9_000, 9_600), SubtitleWord(2, "dua", 40_100, 40_600)]
    lines = [SubtitleLine(9_000, 40_600, "satu dua", words)]
    out = cuts.remap_lines(lines, REORDERED)
    assert [(ln.text, ln.start_ms, ln.end_ms) for ln in out] == [
        ("dua", 100, 600), ("satu", 19_000, 19_600)]
    assert [w.start_ms for w in out[1].words] == [19_000]


def test_remap_lines_drops_removed_words():
    def word(i, a, text_):
        return SubtitleWord(i, text_, a, a + 500)

    lines = [
        SubtitleLine(9_000, 25_500, "satu dua", [word(1, 9_000, "satu"), word(2, 25_000, "dua")]),
        SubtitleLine(30_000, 31_000, "hilang", []),
        SubtitleLine(41_000, 42_000, "tiga", []),
    ]
    out = cuts.remap_lines(lines, PARTS)
    assert [(ln.text, ln.start_ms, ln.end_ms) for ln in out] == [
        ("satu", 9_000, 9_500), ("tiga", 11_000, 12_000)]


def test_edit_updates_duration_and_trim_keeps_cuts(api, colored):
    body = put_edit(api, 3, PARTS).json()
    assert (body["start_ms"], body["end_ms"], body["duration_ms"]) == (0, 50_000, 20_000)
    plain = {"speed": 1.0, "transition": "none"}
    assert body["segments"] == [{"start_ms": 0, "end_ms": 10_000, **plain},
                                {"start_ms": 40_000, "end_ms": 50_000, **plain}]
    trimmed = api.patch("/api/v1/clips/3", json={"start_ms": 2_000}).json()
    assert trimmed["duration_ms"] == 18_000 and len(trimmed["segments"]) == 2
    # memotong lalu menyambung lagi (tanpa hapus) tidak mengubah durasi
    split = put_edit(api, 3, [(2_000, 20_000), (20_000, 50_000)]).json()
    assert split["duration_ms"] == 48_000
    whole = put_edit(api, 3, [(2_000, 50_000)]).json()
    assert whole["segments"] == [{"start_ms": 2_000, "end_ms": 50_000, **plain}]


def test_approved_clip_keeps_br004(api, colored):
    short = put_edit(api, 3, [(0, 5_000), (40_000, 45_000)])
    assert short.status_code == 400 and "15" in short.json()["error"]["message"]
    wide = put_edit(api, 3, [(0, 50_000), (55_000, 60_000)])
    assert wide.status_code == 200  # rentang sumber 60 dtk, hasil 55 dtk
    assert put_edit(api, 3, [(0, 10_000), (9_000, 40_000)]).status_code == 400
    # kandidat boleh < 15 dtk, tetapi tidak bisa disetujui
    assert put_edit(api, 2, [(10_000, 18_000)]).status_code == 200
    assert api.post("/api/v1/clips/2/approve").status_code == 400


def test_result_and_source_span_limits(api, colored):
    """BR-004: hasil ≤ 3 menit; potongan boleh tersebar sampai 10 menit video sumber."""
    with colored.begin() as conn:
        conn.execute(text("UPDATE source_streams SET duration_ms = 900000"))
    assert put_edit(api, 3, [(0, 180_000)]).status_code == 200
    assert put_edit(api, 3, [(0, 180_001)]).status_code == 400
    assert put_edit(api, 3, [(0, 90_000), (510_000, 600_000)]).json()["duration_ms"] == 180_000
    assert put_edit(api, 3, [(0, 90_000), (510_001, 600_001)]).status_code == 400
    # kandidat boleh > 3 menit selagi disusun, tetapi tidak melewati bahan 10 menit
    assert put_edit(api, 2, [(10_000, 500_000)]).status_code == 200
    assert api.post("/api/v1/clips/2/approve").status_code == 400
    assert put_edit(api, 2, [(10_000, 700_000)]).status_code == 400
    assert put_edit(api, 2, [(10_000, 100_000), (400_000, 450_000)]).status_code == 200
    assert api.post("/api/v1/clips/2/approve").status_code == 200


def test_detail_reports_untranscribed_parts(api, colored):
    """Bagian terpakai di luar potongan transkripsi dilaporkan agar subtitle tidak diam-diam hilang."""
    with colored.begin() as conn:
        conn.execute(text("UPDATE source_streams SET duration_ms = 900000"))
    assert api.get("/api/v1/clips/3").json()["untranscribed_ms"] == 0  # transkripsi 0–60 dtk
    body = put_edit(api, 3, [(0, 20_000), (50_000, 90_000)]).json()
    assert body["untranscribed_ms"] == 30_000
    # bagian yang dibuang (20–50 dtk) tidak dihitung, termasuk yang belum ditranskripsi
    assert put_edit(api, 3, [(0, 20_000), (100_000, 120_000)]).json()["untranscribed_ms"] == 20_000


def test_completing_transcript_reopens_rendered_clip(api, colored):
    with colored.begin() as conn:
        conn.execute(text("UPDATE source_streams SET duration_ms = 900000"))
        conn.execute(text(
            "UPDATE clips SET status = 'rendered', end_ms = 90000, output_video_path = 'x.mp4', "
            "render_manifest = :m WHERE id = 3"), {"m": '{"manifest_version":1}'})
    assert api.post("/api/v1/clips/3/transcribe").status_code == 202
    body = api.get("/api/v1/clips/3").json()
    assert body["status"] == "approved" and body["needs_rerender"] is True


def test_crop_preview_skips_long_material(api, colored):
    with colored.begin() as conn:
        conn.execute(text("UPDATE source_streams SET duration_ms = 900000"))
        conn.execute(text("UPDATE clips SET status = 'candidate', end_ms = 200000 WHERE id = 3"))
    body = api.get("/api/v1/clips/3/crop-path", params={"preset": "irl"}).json()
    assert body["too_long"] is True and body["points"] == []


def test_long_translation_is_sent_in_batches():
    from klipin.providers.llm import FakeTranslator
    from klipin.subtitles import translate

    translator = FakeTranslator()
    lines = [f"line {i}" for i in range(47)]
    out = translate.translate_in_batches(translator, lines, source_language="en",
                                         context_before=[], context_after=[])
    assert out == [f"[ID] line {i}" for i in range(47)]
    assert translator.calls == [20, 20, 7]


def test_database_rejects_short_approved_result(colored):
    with pytest.raises(IntegrityError), colored.begin() as conn:
        conn.execute(text("UPDATE clips SET cut_ms = 40000 WHERE id = 3"))


def test_render_cuts_video_audio_and_subtitles(api, colored):
    assert put_edit(api, 3, PARTS).status_code == 200
    assert api.post("/api/v1/clips/3/render").status_code == 202
    run_job(claim(colored, heavy=True))
    detail = api.get("/api/v1/clips/3").json()
    assert detail["status"] == "rendered", detail["render_error"]
    assert detail["needs_rerender"] is False
    assert detail["render_manifest"]["inputs"]["cuts"] == [[0, 10_000], [40_000, 50_000]]

    mp4, srt = (Path(p) for p in q(
        colored, "SELECT output_video_path, output_srt_path FROM clips WHERE id = 3")[0])
    assert abs(float(ffprobe_json(mp4)["format"]["duration"]) - 20.0) <= 0.1
    red, blue = pixel(mp4, 9.8), pixel(mp4, 10.2)
    assert red[0] > 180 and red[2] < 80
    assert blue[2] > 180 and blue[0] < 80
    # bagian hijau (satu-satunya yang bersuara) ikut terbuang dari gambar dan suara
    for second in (1.0, 5.0, 10.5, 15.0, 19.0):
        assert peak(mp4, second) < 0.01, second
        assert pixel(mp4, second)[1] < 80, second
    content = srt.read_text(encoding="utf-8")
    assert "awal" in content and "akhir" in content and "dibuang" not in content
    assert "00:00:15,000 -->" in content  # kata di 45 dtk sumber → 15 dtk hasil

    # mengembalikan potongan membuat Klip perlu render ulang
    restored = put_edit(api, 3, [(0, 50_000)]).json()
    assert restored["status"] == "approved" and restored["needs_rerender"] is True


def test_preview_render_across_a_cut(api, colored):
    assert put_edit(api, 3, PARTS).status_code == 200
    # 8 dtk sumber = 8 dtk hasil → jendela 5 dtk melewati sambungan di 10 dtk hasil
    assert api.post("/api/v1/clips/3/preview-render", json={"at_ms": 8_000}).status_code == 202
    ctx = claim(colored, heavy=False)
    run_job(ctx)
    assert q(colored, "SELECT status, error_message FROM jobs WHERE id = :i", i=ctx.id)[0] == (
        "succeeded", None)
    from klipin.config import get_config

    out = next((get_config().klipin_home / "streams" / "1" / "previews").glob("*.mp4"))
    assert abs(float(ffprobe_json(out)["format"]["duration"]) - 5.0) <= 0.15
    assert pixel(out, 1.0)[0] > 180 and pixel(out, 3.0)[2] > 180


def test_render_reordered_parts(api, colored):
    """Biru (40–50 dtk) ditaruh sebelum merah (0–10 dtk); subtitle ikut pindah."""
    r = put_edit(api, 3, REORDERED)
    assert r.status_code == 200, r.text
    detail = r.json()
    assert (detail["start_ms"], detail["end_ms"], detail["duration_ms"]) == (0, 50_000, 20_000)
    assert [s["start_ms"] for s in detail["segments"]] == [40_000, 0]
    assert api.post("/api/v1/clips/3/render").status_code == 202
    run_job(claim(colored, heavy=True))
    assert api.get("/api/v1/clips/3").json()["status"] == "rendered"
    mp4, srt = (Path(p) for p in q(
        colored, "SELECT output_video_path, output_srt_path FROM clips WHERE id = 3")[0])
    assert abs(float(ffprobe_json(mp4)["format"]["duration"]) - 20.0) <= 0.1
    assert pixel(mp4, 2.0)[2] > 180 and pixel(mp4, 9.8)[2] > 180
    assert pixel(mp4, 10.2)[0] > 180 and pixel(mp4, 18.0)[0] > 180
    content = srt.read_text(encoding="utf-8")
    # "akhir" (45 dtk sumber) jadi 5 dtk hasil, "awal" (1 dtk sumber) jadi 11 dtk hasil
    assert content.index("akhir") < content.index("awal")
    assert "00:00:05,000 -->" in content and "00:00:11,000 -->" in content


def test_reorder_cannot_reuse_source(api, colored):
    r = put_edit(api, 3, [(40_000, 50_000), (0, 10_000), (45_000, 48_000)])
    assert r.status_code == 400 and "dua kali" in r.json()["error"]["message"]


def test_render_keeps_audio_in_sync_with_picture(api, colored):
    """Tiga potongan: hanya yang tengah bersuara, dan suaranya harus jatuh tepat di gambarnya."""
    assert put_edit(api, 3, [(0, 5_000), (25_000, 30_000), (45_000, 50_000)]).status_code == 200
    assert api.post("/api/v1/clips/3/render").status_code == 202
    run_job(claim(colored, heavy=True))
    mp4 = Path(q(colored, "SELECT output_video_path FROM clips WHERE id = 3")[0][0])
    assert abs(float(ffprobe_json(mp4)["format"]["duration"]) - 15.0) <= 0.1
    assert peak(mp4, 4.3, 0.6) < 0.01 and peak(mp4, 10.1, 0.6) < 0.01
    assert peak(mp4, 5.1, 0.3) > 0.05 and peak(mp4, 9.6, 0.3) > 0.05
    assert pixel(mp4, 5.2)[1] > 100 and pixel(mp4, 9.8)[1] > 100


def test_speed_and_transition_mapping():
    fast = cuts.Piece(0, 10_000, 2.0, "fade_black")
    parts = [fast, cuts.Piece(40_000, 50_000)]
    assert cuts.check(parts) is None
    assert cuts.total_ms(parts) == 15_000
    assert [cuts.to_output(parts, s) for s in (4_000, 10_000, 45_000)] == [2_000, 5_000, 10_000]
    # jendela 3–7 dtk hasil: 6–10 dtk sumber (2x, transisi ikut karena ujungnya di dalam) + 40–42
    win = cuts.window(parts, 3_000, 7_000)
    assert cuts.key(win) == [(6_000, 10_000, 2.0, "fade_black"), (40_000, 42_000, 1.0, "none")]
    # stored/of bolak-balik; potongan 1x tanpa transisi tetap [a, b]
    assert cuts.stored(parts) == [[0, 10_000, 2.0, "fade_black"], [40_000, 50_000]]
    assert cuts.key(cuts.of(0, 50_000, cuts.stored(parts))) == cuts.key(parts)
    assert cuts.stored([cuts.Piece(0, 9_000, 0.5)]) == [[0, 9_000, 0.5, "none"]]
    # kecepatan beda tidak digabung walau bersambung di sumber
    assert len(cuts.merge([cuts.Piece(0, 5_000, 2.0), cuts.Piece(5_000, 9_000)])) == 2
    assert cuts.check([cuts.Piece(0, 5_000, 3.0)]) == "Kecepatan potongan harus 0,5x–2x."


def seg(a, b, speed=1.0, transition="none"):
    return {"start_ms": a, "end_ms": b, "speed": speed, "transition": transition}


def test_render_speed_and_fade_transition(api, colored):
    """Merah 0–10 dtk pada 2x lalu fade hitam ke biru 40–50 dtk: hasil 15 dtk."""
    r = api.put("/api/v1/clips/3/edit", json={
        "segments": [seg(0, 10_000, 2.0, "fade_black"), seg(40_000, 50_000)],
        "layers": [], "source_volume_pct": 100})
    assert r.status_code == 200, r.text
    assert r.json()["duration_ms"] == 15_000
    assert api.post("/api/v1/clips/3/render").status_code == 202
    run_job(claim(colored, heavy=True))
    assert api.get("/api/v1/clips/3").json()["status"] == "rendered"
    mp4 = Path(q(colored, "SELECT output_video_path FROM clips WHERE id = 3")[0][0])
    assert abs(float(ffprobe_json(mp4)["format"]["duration"]) - 15.0) <= 0.1
    assert pixel(mp4, 2.0)[0] > 180  # merah penuh
    assert max(pixel(mp4, 4.97)) < 70 and max(pixel(mp4, 5.03)) < 70  # gelap di sambungan
    assert pixel(mp4, 7.0)[2] > 180  # biru penuh


def test_slow_motion_result_longer_than_source(api, colored):
    """Hijau 20–30 dtk (bersuara) pada 0,5x = hasil 20 dtk dari bahan 10 dtk; tetap bisa disetujui."""
    r = api.put("/api/v1/clips/2/edit", json={
        "segments": [seg(20_000, 30_000, 0.5)], "layers": [], "source_volume_pct": 100})
    assert r.status_code == 200, r.text
    assert r.json()["duration_ms"] == 20_000
    assert api.post("/api/v1/clips/2/approve").status_code == 200
    assert q(colored, "SELECT cut_ms FROM clips WHERE id = 2")[0][0] == -10_000
    assert api.post("/api/v1/clips/2/render").status_code == 202
    run_job(claim(colored, heavy=True))
    detail = api.get("/api/v1/clips/2").json()
    assert detail["status"] == "rendered", detail["render_error"]
    mp4 = Path(q(colored, "SELECT output_video_path FROM clips WHERE id = 2")[0][0])
    assert abs(float(ffprobe_json(mp4)["format"]["duration"]) - 20.0) <= 0.1
    assert pixel(mp4, 18.0)[1] > 100
    assert peak(mp4, 1.0) > 0.05 and peak(mp4, 18.0) > 0.05  # suara terdengar sepanjang hasil
