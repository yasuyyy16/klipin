"""Rasio hasil & area tampil Klip lewat API, plus Manifest Render (FR-031, keputusan #87)."""

from sqlalchemy import text

from klipin import render_manifest
from tests.integration.test_render_handler import setup_stream  # noqa: F401 (fixture)

CROP = {"x": 0.25, "y": 0.25, "w": 0.5, "h": 0.5}


def sql(engine, statement: str) -> None:
    with engine.begin() as conn:
        conn.execute(text(statement))


def inputs(engine, clip_id: int) -> dict:
    with engine.connect() as conn:
        return render_manifest.build_inputs(conn, clip_id)


def test_patch_aspect_ratio_and_crop_roundtrip(api, setup_stream):  # noqa: F811
    before = api.get("/api/v1/clips/1").json()
    assert (before["aspect_ratio"], before["frame_crop"]) == ("9:16", None)
    r = api.patch("/api/v1/clips/1", json={"aspect_ratio": "16:9", "frame_crop": CROP})
    assert r.status_code == 200, r.text
    detail = api.get("/api/v1/clips/1").json()
    assert detail["aspect_ratio"] == "16:9" and detail["frame_crop"] == CROP
    assert detail["layout_preset_id"] == before["layout_preset_id"]
    listed = api.get("/api/v1/streams/1/clips").json()
    item = next(c for c in listed["items"] if c["id"] == 1)
    assert item["aspect_ratio"] == "16:9"


def test_patch_frame_crop_null_means_full_frame(api, setup_stream):  # noqa: F811
    api.patch("/api/v1/clips/1", json={"frame_crop": CROP})
    r = api.patch("/api/v1/clips/1", json={"frame_crop": None})
    assert r.status_code == 200
    assert api.get("/api/v1/clips/1").json()["frame_crop"] is None


def test_patch_rejects_bad_crop_and_ratio(api, setup_stream):  # noqa: F811
    r = api.patch("/api/v1/clips/1", json={"frame_crop": {"x": 0, "y": 0, "w": 0.5, "h": 0.8}})
    assert r.status_code == 400
    err = r.json()["error"]
    assert err["code"] == "VALIDATION_ERROR" and err["fields"]["frame_crop"] == "Area tampil harus berasio 16:9."
    assert api.patch("/api/v1/clips/1", json={"aspect_ratio": "1:1"}).status_code == 400
    assert api.patch("/api/v1/clips/1", json={"aspect_ratio": None}).status_code == 400
    bad = {"x": 0.9, "y": 0, "w": 0.5, "h": 0.5}
    assert api.patch("/api/v1/clips/1", json={"frame_crop": bad}).status_code == 400


def test_patch_crop_without_source_size_skips_ratio_check(api, setup_stream):  # noqa: F811
    db, _ = setup_stream
    sql(db, "UPDATE source_streams SET video_width = NULL, video_height = NULL")
    r = api.patch("/api/v1/clips/1", json={"frame_crop": {"x": 0, "y": 0, "w": 0.5, "h": 0.8}})
    assert r.status_code == 200


def test_patch_aspect_rejected_when_source_deleted_or_rendering(api, setup_stream):  # noqa: F811
    db, _ = setup_stream
    sql(db, "UPDATE clips SET status = 'rendering' WHERE id = 3")
    r = api.patch("/api/v1/clips/3", json={"aspect_ratio": "16:9"})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "INVALID_STATE")
    sql(db, "UPDATE source_streams SET source_deleted_at = '2026-12-10T00:00:00Z'")
    for body in ({"aspect_ratio": "16:9"}, {"frame_crop": None}):
        r = api.patch("/api/v1/clips/1", json=body)
        assert (r.status_code, r.json()["error"]["code"]) == (409, "SOURCE_DELETED")


def test_manifest_inputs_unchanged_for_9x16(api, setup_stream):  # noqa: F811
    db, _ = setup_stream
    assert "frame" not in inputs(db, 1)
    api.patch("/api/v1/clips/1", json={"aspect_ratio": "16:9", "frame_crop": CROP})
    assert inputs(db, 1)["frame"] == {"aspect_ratio": "16:9", "frame_crop": CROP}
    api.patch("/api/v1/clips/1", json={"aspect_ratio": "9:16"})
    assert "frame" not in inputs(db, 1)  # crop tersimpan tidak memengaruhi render 9:16
