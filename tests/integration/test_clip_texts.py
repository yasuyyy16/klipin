"""FR-029: teks bebas di atas video Klip (simpan, validasi, render libass)."""

import subprocess
from pathlib import Path

import numpy as np

from klipin import texts
from klipin.media import probe
from klipin.worker.loop import claim, run_job
from tests.integration.test_clip_cuts import colored, put_edit  # noqa: F401
from tests.integration.test_render_handler import q, setup_stream  # noqa: F401

TEXT = {"text": "JUDUL BESAR", "start_ms": 2_000, "duration_ms": 4_000, "x_pct": 50,
        "y_pct": 20, "font_size": 120, "color": "#FFFF00", "outline_color": "#000000",
        "outline_width": 6}


def put_texts(api, clip_id: int, items, segments=None):
    body = {"layers": [], "source_volume_pct": 100, "texts": items}
    if segments is not None:
        body["segments"] = [{"start_ms": a, "end_ms": b} for a, b in segments]
    return api.put(f"/api/v1/clips/{clip_id}/edit", json=body)


def yellow_area(video: Path, at_s: float) -> int:
    """Jumlah piksel kuning di sepertiga atas frame."""
    raw = subprocess.run(
        [probe.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-ss", str(at_s), "-i",
         str(video), "-frames:v", "1", "-vf", "crop=1080:640:0:0", "-f", "rawvideo",
         "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    px = np.frombuffer(raw, dtype=np.uint8).reshape(640, 1080, 3).astype(int)
    return int(((px[..., 0] > 200) & (px[..., 1] > 200) & (px[..., 2] < 80)).sum())


def test_texts_saved_validated_and_kept(api, colored):  # noqa: F811
    r = put_texts(api, 3, [TEXT, {**TEXT, "text": "baris 1\nbaris 2", "y_pct": 80}])
    assert r.status_code == 200, r.text
    saved = r.json()["texts"]
    assert [t["text"] for t in saved] == ["JUDUL BESAR", "baris 1\nbaris 2"]
    assert saved[0]["font_size"] == 120 and saved[0]["color"] == "#FFFF00"
    # tanpa kunci `texts`: teks lama tetap
    r = api.put("/api/v1/clips/3/edit", json={"layers": [], "source_volume_pct": 100})
    assert len(r.json()["texts"]) == 2
    # spasi saja diterima (sedang diketik ulang) tetapi tidak dirender
    assert put_texts(api, 3, [{**TEXT, "text": " "}]).status_code == 200
    assert texts.ass_events([{**TEXT, "text": " "}]) == []
    for bad in ({**TEXT, "text": ""}, {**TEXT, "color": "kuning"},
                {**TEXT, "font_size": 500}, {**TEXT, "text": "x" * 201}):
        r = put_texts(api, 3, [bad])
        assert r.status_code == 400, bad
    assert put_texts(api, 3, []).json()["texts"] == []


def test_ass_events_escape_and_offset():
    events = texts.ass_events([{**TEXT, "text": "a{b}\\N\nc"}], offset_ms=1_000)
    assert len(events) == 1
    ev = events[0]
    assert (ev.start, ev.end, ev.layer) == (1_000, 5_000, 1)
    assert ev.text.endswith(r"a\{b\}⧵N\Nc")  # "\N" ketikan Pengguna tidak jadi baris baru
    assert r"\pos(540,384)" in ev.text and r"\fs120" in ev.text and r"\1c&H00FFFF&" in ev.text
    assert texts.ass_events([{**TEXT, "start_ms": 0, "duration_ms": 500}], offset_ms=1_000) == []


def test_render_draws_text_only_in_its_time(api, colored):  # noqa: F811
    # subtitle dimatikan: teks tetap dirender lewat ASS
    api.patch("/api/v1/clips/3", json={"subtitle_overrides": {"words": {},
              "line_breaks_after_word_ids": [], "enabled": False}})
    assert put_texts(api, 3, [TEXT], segments=[(40_000, 50_000), (0, 10_000)]).status_code == 200
    detail = api.get("/api/v1/clips/3").json()
    assert detail["needs_rerender"] is True or detail["status"] != "rendered"
    assert api.post("/api/v1/clips/3/render").status_code == 202
    run_job(claim(colored, heavy=True))
    assert api.get("/api/v1/clips/3").json()["status"] == "rendered"
    mp4 = Path(q(colored, "SELECT output_video_path FROM clips WHERE id = 3")[0][0])
    assert yellow_area(mp4, 1.0) < 50
    assert yellow_area(mp4, 4.0) > 2_000
    assert yellow_area(mp4, 7.0) < 50
    manifest = api.get("/api/v1/clips/3").json()["render_manifest"]
    assert manifest["inputs"]["edit"]["texts"][0]["text"] == "JUDUL BESAR"

    # mengubah teks membuat Klip perlu render ulang
    changed = put_texts(api, 3, [{**TEXT, "text": "JUDUL BARU"}]).json()
    assert changed["needs_rerender"] is True
