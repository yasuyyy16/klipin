"""Kanvas render 9:16 / 16:9 (FR-031, keputusan #87).

`canvas_9x16_baseline.json` direkam dari kode SEBELUM kanvas jadi parameter: keluaran 9:16
harus tetap sama persis, jadi Klip lama tidak berubah.
"""

import json
from pathlib import Path
from types import SimpleNamespace

from klipin import texts
from klipin.media import composite, ffmpeg
from klipin.subtitles.ass import to_ass
from klipin.subtitles.build import SubtitleLine, SubtitleWord
from tests.unit.test_subtitles import FakeStyle

BASELINE = Path(__file__).resolve().parents[1] / "fixtures" / "canvas_9x16_baseline.json"
REGIONS = [SimpleNamespace(role="cam", x=0.72, y=0.05, w=0.25, h=0.3),
           SimpleNamespace(role="content", x=0.0, y=0.0, w=0.7, h=1.0),
           SimpleNamespace(role="face_a", x=0.1, y=0.2, w=0.3, h=0.5),
           SimpleNamespace(role="face_b", x=0.6, y=0.2, w=0.3, h=0.5)]
WORDS = [SubtitleWord(1, "Halo", 10_000, 10_400), SubtitleWord(2, "Dunia", 10_500, 11_100)]
LINE = SubtitleLine(10_000, 11_100, "Halo Dunia", WORDS)
TEXT = {"text": "Judul", "start_ms": 0, "duration_ms": 3000, "x_pct": 50, "y_pct": 10,
        "font_size": 90, "color": "#FFFFFF", "outline_color": "#000000", "outline_width": 6}
LAYERS = [composite.Layer(Path("a.png"), "image", "overlay", start_ms=1000, x_pct=30,
                          y_pct=20, width_pct=35),
          composite.Layer(Path("b.mp4"), "video", "overlay", asset_duration_ms=5000, fit="full"),
          composite.Layer(Path("c.mp4"), "video", "intro", asset_duration_ms=2000)]


def outputs(**canvas) -> dict:
    out = {f"layout_{p}": ffmpeg.plan_layout(p, REGIONS, 1920, 1080).filter
           for p in ("gaming", "split_two", "custom", "center_crop")}
    for mode in ("word_highlight", "sentence"):
        ass = to_ass([LINE], FakeStyle(mode=mode), clip_start_ms=10_000, **canvas)
        out[f"ass_{mode}"] = ass
        out[f"text_{mode}"] = texts.add_to_ass(ass, [TEXT], **canvas)
    built = composite.build("[0:v]scale=1080:1920[vout]", LAYERS, clip_ms=20_000,
                            window_ms=20_000, **canvas)
    out["composite"] = built.filtergraph
    return out


def test_9x16_outputs_unchanged():
    assert outputs() == json.loads(BASELINE.read_text(encoding="utf-8"))


def test_plan_frame_full_and_cropped():
    full = ffmpeg.plan_frame(None, 1920, 1080)
    assert full.panels[0][0] == ffmpeg.Box(0, 0, 1920, 1080)
    assert "scale=1920:1080" in full.filter and full.filter.endswith("[vout]")
    crop = ffmpeg.plan_frame({"x": 0.25, "y": 0.25, "w": 0.5, "h": 0.5}, 1920, 1080)
    assert crop.panels[0][0] == ffmpeg.Box(480, 270, 960, 540)


def test_plan_frame_portrait_source_cover():
    box = ffmpeg.plan_frame(None, 480, 854).panels[0][0]
    assert (box.w, box.h) == (480, 270)
    assert box.y % 2 == 0 and 0 <= box.y and box.y + box.h <= 854


def test_to_ass_16x9_canvas_keeps_font_size():
    ass = to_ass([LINE], FakeStyle(mode="sentence", font_size=80), canvas=(1920, 1080))
    assert "PlayResX: 1920" in ass and "PlayResY: 1080" in ass
    assert ",80," in next(line for line in ass.splitlines() if line.startswith("Style: Default"))


def test_text_and_layers_follow_16x9_canvas():
    ass = to_ass([], FakeStyle(), canvas=(1920, 1080))
    with_text = texts.add_to_ass(ass, [TEXT], canvas=(1920, 1080))
    assert r"\pos(960,108)" in with_text and r"\fs90" in with_text
    graph = composite.build("[0:v]scale=1920:1080[vout]", LAYERS, clip_ms=20_000,
                            window_ms=20_000, canvas=(1920, 1080)).filtergraph
    assert "scale=672:-2" in graph and "x=576-w/2:y=216-h/2" in graph
    assert "scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080" in graph
    assert "pad=1920:1080" in graph
