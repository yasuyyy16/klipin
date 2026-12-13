"""Gambar atau video per adegan Naskah (FR-033, K-99)."""

import pytest
from sqlalchemy import text

from tests.integration.test_job_voice_script import URL, _llm_key, approved  # noqa: F401


@pytest.fixture
def asset(engine):
    def make(kind="image", ext="png"):
        with engine.begin() as conn:
            return conn.execute(text(
                "INSERT INTO media_assets (kind, name, ext, size_bytes, duration_ms) "
                "VALUES (:k, :n, :e, 10, :d) RETURNING id"),
                {"k": kind, "n": f"a.{ext}", "e": ext, "d": None if kind == "image" else 5000},
            ).scalar()
    return make


def put(api, script_id, index, asset_id):
    return api.put(f"{URL}/{script_id}/scenes/{index}/visual", json={"asset_id": asset_id})


def test_pick_replace_and_clear(api, asset):
    s = approved(api)
    image, video = asset(), asset("video", "mp4")
    resp = put(api, s["id"], 0, image)
    assert resp.status_code == 200, resp.text
    assert resp.json()["scenes"][0]["asset"]["id"] == image
    assert put(api, s["id"], 0, video).json()["scenes"][0]["asset"]["kind"] == "video"
    assert put(api, s["id"], 0, None).json()["scenes"][0]["asset"] is None


def test_rejects_wrong_input(api, asset):
    s = approved(api)
    assert put(api, s["id"], 0, asset("audio", "mp3")).status_code == 400
    assert put(api, s["id"], 0, 999).status_code == 404
    assert put(api, s["id"], 3, asset()).status_code == 404
    assert put(api, s["id"], -1, asset()).status_code == 404
    assert put(api, 999, 0, asset()).status_code == 404


def test_visual_follows_its_scene_in_review(api, asset):
    s = approved(api)
    image = asset()
    put(api, s["id"], 1, image)
    scenes = api.post(f"{URL}/{s['id']}/reopen").json()["scenes"]
    assert [x["asset_id"] for x in scenes] == [None, image, None]
    after = api.patch(f"{URL}/{s['id']}", json={"scenes": scenes[1:]}).json()
    assert [x["asset_id"] for x in after["scenes"]] == [image, None]
    scenes[1]["asset_id"] = 999
    assert api.patch(f"{URL}/{s['id']}", json={"scenes": scenes}).status_code == 404


def test_rewrite_clears_visuals(api, asset):
    s = approved(api)
    put(api, s["id"], 0, asset())
    api.post(f"{URL}/{s['id']}/reopen")
    rewritten = api.post(f"{URL}/{s['id']}/write").json()
    assert all(x["asset_id"] is None for x in rewritten["scenes"])


def test_locked_while_job_runs(api, asset):
    s = approved(api)
    image = asset()
    assert api.post(f"{URL}/{s['id']}/voice").status_code == 202
    assert put(api, s["id"], 0, image).status_code == 409


def test_used_file_cannot_be_deleted(api, asset):
    s = approved(api)
    image = asset()
    put(api, s["id"], 0, image)
    put(api, s["id"], 2, image)
    listed = {a["id"]: a for a in api.get("/api/v1/assets").json()["items"]}
    assert listed[image]["script_count"] == 1
    resp = api.delete(f"/api/v1/assets/{image}")
    assert resp.status_code == 409
    assert resp.json()["error"]["message"] == (
        "File masih dipakai di 1 naskah. Ganti gambar di naskah itu dulu.")
    put(api, s["id"], 0, None)
    put(api, s["id"], 2, None)
    assert api.delete(f"/api/v1/assets/{image}").status_code == 200
