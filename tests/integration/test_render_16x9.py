"""Render Klip 16:9 ke 1920×1080 dengan Area tampil (FR-031, keputusan #87)."""

import json
from pathlib import Path

from sqlalchemy import text

from klipin.worker.loop import claim, run_job
from tests.integration.test_render_handler import ffprobe_json, q, setup_stream  # noqa: F401


def video_size(path: Path) -> tuple[int, int]:
    s = next(s for s in ffprobe_json(path)["streams"] if s["codec_type"] == "video")
    return s["width"], s["height"]


def set_clip(engine, clip_id: int, aspect: str, crop: dict | None) -> None:
    with engine.begin() as conn:
        conn.execute(text("UPDATE clips SET aspect_ratio = :a, frame_crop = :c WHERE id = :i"),
                     {"a": aspect, "c": json.dumps(crop) if crop else None, "i": clip_id})


def test_render_16x9_final_and_preview(api, setup_stream, home):  # noqa: F811
    db, _ = setup_stream
    crop = {"x": 0.25, "y": 0.25, "w": 0.5, "h": 0.5}
    assert api.patch("/api/v1/clips/3", json={"aspect_ratio": "16:9", "frame_crop": crop}).status_code == 200

    assert api.post("/api/v1/clips/3/render").status_code == 202
    run_job(claim(db, heavy=True))
    detail = api.get("/api/v1/clips/3").json()
    assert detail["status"] == "rendered", detail["render_error"]
    assert detail["render_manifest"]["output"]["width"] == 1920
    assert detail["render_manifest"]["output"]["height"] == 1080
    assert detail["render_manifest"]["inputs"]["frame"]["frame_crop"] == crop
    mp4 = Path(q(db, "SELECT output_video_path FROM clips WHERE id = 3")[0][0])
    assert video_size(mp4) == (1920, 1080)
    ass = max((home / "streams" / "1" / "render").glob("clip_3_final_*.ass"))
    assert "PlayResY: 1080" in ass.read_text(encoding="utf-8")

    r = api.post("/api/v1/clips/3/preview-render")
    assert r.status_code == 202, r.text
    run_job(claim(db, heavy=False))
    preview = home / "streams" / "1" / "previews"
    assert video_size(next(preview.glob("clip_3*.mp4"))) == (1920, 1080)


def test_render_16x9_fits_crop_when_size_was_unknown(api, setup_stream):  # noqa: F811
    db, _ = setup_stream
    # Mode Ringan: ukuran belum diketahui saat kotak digambar, rasionya bebas
    set_clip(db, 3, "16:9", {"x": 0.0, "y": 0.0, "w": 0.5, "h": 0.9})
    with db.begin() as conn:
        conn.execute(text("UPDATE source_streams SET video_width = NULL, video_height = NULL"))
    assert api.post("/api/v1/clips/3/render").status_code == 202
    run_job(claim(db, heavy=True))
    assert api.get("/api/v1/clips/3").json()["status"] == "rendered"
    mp4 = Path(q(db, "SELECT output_video_path FROM clips WHERE id = 3")[0][0])
    assert video_size(mp4) == (1920, 1080)


def test_render_9x16_ignores_stored_crop(api, setup_stream):  # noqa: F811
    db, _ = setup_stream
    set_clip(db, 3, "9:16", {"x": 0.25, "y": 0.25, "w": 0.5, "h": 0.5})
    assert api.post("/api/v1/clips/3/render").status_code == 202
    run_job(claim(db, heavy=True))
    mp4 = Path(q(db, "SELECT output_video_path FROM clips WHERE id = 3")[0][0])
    assert video_size(mp4) == (1080, 1920)


def test_qa_sheet_for_16x9_clip_is_landscape(api, setup_stream, home):  # noqa: F811
    from klipin.media.probe import probe_video
    from klipin.qa_sheet import generate_qa_sheets

    db, _ = setup_stream
    set_clip(db, 3, "16:9", None)
    assert api.post("/api/v1/clips/3/render").status_code == 202
    run_job(claim(db, heavy=True))
    res = generate_qa_sheets(db, home, 3)
    mobile = probe_video(res.mobile_path)
    assert (mobile.width, mobile.height) == (640, 360)
    assert res.mobile_path.name == "clip_3_mobile_640x360.png"
    sheet = probe_video(res.contact_sheet_path)
    assert sheet.height % 270 == 0  # ubin 480×270
