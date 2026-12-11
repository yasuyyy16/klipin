"""FR-030 / K-84: Layout Tersimpan (simpan, ubah, hapus, terapkan)."""

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

CAM = {"role": "cam", "x": 0.65, "y": 0.5, "w": 0.3, "h": 0.4}
CONTENT = {"role": "content", "x": 0.0, "y": 0.0, "w": 0.65, "h": 1.0}
TEXT = {"text": "JUDUL", "start_ms": 1_000, "duration_ms": 3_000, "x_pct": 50, "y_pct": 20,
        "font_size": 90, "color": "#FFFF00", "outline_color": "#000000", "outline_width": 4}
OVERLAY = {"asset_id": 1, "role": "overlay", "start_ms": 0, "duration_ms": None,
           "trim_start_ms": 0, "fit": "box", "x_pct": 80, "y_pct": 10, "width_pct": 20,
           "volume_pct": 100, "loop": False}


def q(engine, sql, **params):
    with engine.connect() as conn:
        return conn.execute(text(sql), params).all()


def preset_id(engine, code):
    return q(engine, "SELECT id FROM layout_presets WHERE code = :c", c=code)[0][0]


@pytest.fixture
def db(engine):
    """Stream 1 (Kanal 4) berisi Klip 10–14, stream 2 berisi Klip 20; file pustaka 1 & 2."""
    crop = preset_id(engine, "center_crop")
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO channels (id, platform, external_id, name) "
                          "VALUES (4, 'youtube', 'UC1', 'Kanal Gaming')"))
        conn.execute(text(
            "INSERT INTO source_streams (id, channel_id, source_type, platform, source_url, title, "
            "status, video_path, duration_ms) VALUES "
            "(1, 4, 'vod_url', 'youtube', 'https://youtu.be/a', 'Stream A', 'ready', 'x', 600000), "
            "(2, 4, 'vod_url', 'youtube', 'https://youtu.be/b', 'Stream B', 'ready', 'x', 600000)"))
        for cid, sid, status, end in [(10, 1, "candidate", 30_000), (11, 1, "approved", 20_000),
                                      (12, 1, "rejected", 20_000), (13, 1, "rendered", 20_000),
                                      (14, 1, "rendering", 20_000), (20, 2, "candidate", 20_000)]:
            conn.execute(text(
                "INSERT INTO clips (id, source_stream_id, origin, status, start_ms, end_ms, "
                "layout_preset_id, subtitle_style_id, output_video_path, render_manifest) "
                "VALUES (:id, :s, 'auto', :st, 0, :end, :p, 1, :out, :rm)"),
                {"id": cid, "s": sid, "st": status, "end": end, "p": crop,
                 "out": "x.mp4" if status == "rendered" else None,
                 "rm": '{"manifest_version":1}' if status == "rendered" else None})
        conn.execute(text("INSERT INTO media_assets (id, kind, name, ext, size_bytes, width, "
                          "height) VALUES (1, 'image', 'logo.png', 'png', 10, 100, 100), "
                          "(2, 'image', 'stiker.png', 'png', 10, 100, 100)"))
    return engine


def arrange(api, engine, clip_id=10):
    """Klip `gaming` dengan Region Cam, 1 overlay, 1 teks, posisi & aktif subtitle."""
    gaming = preset_id(engine, "gaming")
    assert api.patch(f"/api/v1/clips/{clip_id}", json={
        "layout_preset_id": gaming, "subtitle_style_id": 2,
        "subtitle_overrides": {"words": {}, "line_breaks_after_word_ids": [],
                               "position_y_pct": 40, "enabled": False}}).status_code == 200
    r = api.put(f"/api/v1/clips/{clip_id}/regions", json={"regions": [CAM, CONTENT]})
    assert r.status_code == 200, r.text
    r = api.put(f"/api/v1/clips/{clip_id}/edit", json={
        "layers": [OVERLAY], "source_volume_pct": 80, "texts": [TEXT]})
    assert r.status_code == 200, r.text


def save(api, name="Gaming AUSTAR", clip_id=10):
    return api.post("/api/v1/saved-layouts", json={"name": name, "clip_id": clip_id})


def test_schema_name_unique_and_asset_restricted(db):
    with db.begin() as conn:
        conn.execute(text("INSERT INTO saved_layouts (id, name, layout_preset_id) "
                          "VALUES (1, 'Gaming', 1)"))
        conn.execute(text("INSERT INTO saved_layout_layers (saved_layout_id, asset_id, role, "
                          "sort_order) VALUES (1, 1, 'overlay', 0)"))
    with pytest.raises(IntegrityError), db.begin() as conn:
        conn.execute(text("INSERT INTO saved_layouts (name, layout_preset_id) VALUES ('gaming', 1)"))
    with pytest.raises(IntegrityError), db.begin() as conn:
        conn.execute(text("DELETE FROM media_assets WHERE id = 1"))
    with db.begin() as conn:
        conn.execute(text("DELETE FROM saved_layouts WHERE id = 1"))
        assert conn.execute(text("SELECT count(*) FROM saved_layout_layers")).scalar() == 0


def test_save_snapshot_contents(api, db):
    arrange(api, db)
    r = save(api)
    assert r.status_code == 201, r.text
    item = r.json()
    assert item["name"] == "Gaming AUSTAR"
    assert item["layout_preset"]["code"] == "gaming"
    assert (item["region_count"], item["layer_count"], item["text_count"]) == (2, 1, 1)
    assert item["subtitle_style_id"] == 2
    row = q(db, "SELECT regions, subtitle_placement, source_volume_pct, texts "
                "FROM saved_layouts WHERE id = :i", i=item["id"])[0]
    assert '"cam"' in row[0] and '"content"' in row[0]
    assert row[1] == '{"position_y_pct": 40, "enabled": false}'
    assert row[2] == 80 and '"JUDUL"' in row[3] and '"id"' not in row[3]
    assert api.get("/api/v1/saved-layouts").json()["items"] == [item]


def test_save_uses_channel_regions_when_clip_has_no_override(api, db):
    gaming = preset_id(db, "gaming")
    with db.begin() as conn:
        conn.execute(text("UPDATE clips SET layout_preset_id = :p WHERE id = 20"), {"p": gaming})
        for r in (CAM, CONTENT):
            conn.execute(text("INSERT INTO cam_regions (channel_id, role, x, y, w, h) "
                              "VALUES (4, :role, :x, :y, :w, :h)"), r)
    assert save(api, clip_id=20).json()["region_count"] == 2


def test_name_unique_case_insensitive_and_limit(api, db):
    first = save(api).json()
    r = save(api, "  gaming austar ")
    assert r.status_code == 409
    assert r.json()["error"]["message"] == "Nama layout sudah dipakai."
    assert r.json()["error"]["fields"]["existing_saved_layout_id"] == str(first["id"])
    assert save(api, "   ").status_code == 400
    assert save(api, "x" * 61).status_code == 400
    assert save(api, "Baru", clip_id=999).status_code == 404
    for n in range(49):
        assert save(api, f"Layout {n}").status_code == 201
    r = save(api, "Satu lagi")
    assert r.status_code == 409
    assert r.json()["error"]["message"] == "Maksimal 50 layout tersimpan."


def test_rename_overwrite_delete(api, db):
    arrange(api, db)
    item = save(api).json()
    other = save(api, "Lain", clip_id=20).json()
    lid = item["id"]
    r = api.patch(f"/api/v1/saved-layouts/{lid}", json={"name": "Gaming Baru"})
    assert r.status_code == 200 and r.json()["name"] == "Gaming Baru"
    assert api.patch(f"/api/v1/saved-layouts/{lid}", json={"name": "gaming baru"}).status_code == 200
    assert api.patch(f"/api/v1/saved-layouts/{lid}", json={"name": "LAIN"}).status_code == 409
    r = api.patch(f"/api/v1/saved-layouts/{lid}", json={"clip_id": 20})
    assert r.status_code == 200
    assert r.json()["layout_preset"]["code"] == "center_crop"
    assert (r.json()["layer_count"], r.json()["text_count"], r.json()["region_count"]) == (0, 0, 0)
    assert api.patch(f"/api/v1/saved-layouts/{lid}", json={}).status_code == 400
    assert api.patch("/api/v1/saved-layouts/999", json={"name": "x"}).status_code == 404
    assert api.delete(f"/api/v1/saved-layouts/{lid}").json() == {"deleted": True}
    assert [i["id"] for i in api.get("/api/v1/saved-layouts").json()["items"]] == [other["id"]]
    assert api.delete(f"/api/v1/saved-layouts/{lid}").status_code == 404


def apply(api, clip_id, layout_id, to_stream=False):
    return api.post(f"/api/v1/clips/{clip_id}/apply-layout",
                    json={"saved_layout_id": layout_id, "apply_to_stream_clips": to_stream})


def test_apply_replaces_everything_but_keeps_words(api, db):
    arrange(api, db)
    lid = save(api).json()["id"]
    api.patch("/api/v1/clips/20", json={"subtitle_overrides": {
        "words": {"5": "gue"}, "line_breaks_after_word_ids": [7], "position_x_pct": 20}})
    api.put("/api/v1/clips/20/edit", json={"layers": [{**OVERLAY, "asset_id": 2}],
                                          "source_volume_pct": 100, "texts": []})
    r = apply(api, 20, lid)
    assert r.status_code == 200, r.text
    body = r.json()
    clip = body["clip"]
    assert body["affected_clip_ids"] == [] and body["warnings"] == []
    assert clip["layout_preset"]["code"] == "gaming"
    assert clip["regions"]["source"] == "clip"
    assert sorted(x["role"] for x in clip["regions"]["items"]) == ["cam", "content"]
    assert [x["asset_id"] for x in clip["layers"]] == [1]
    assert [t["text"] for t in clip["texts"]] == ["JUDUL"]
    assert clip["source_volume_pct"] == 80 and clip["subtitle_style_id"] == 2
    assert clip["subtitle_overrides"] == {"words": {"5": "gue"}, "line_breaks_after_word_ids": [7],
                                          "position_y_pct": 40, "enabled": False}


def test_apply_clips_to_shorter_clip(api, db):
    arrange(api, db)  # Klip 10: 30 dtk
    api.put("/api/v1/clips/10/edit", json={
        "source_volume_pct": 100,
        "layers": [OVERLAY, {**OVERLAY, "asset_id": 2, "start_ms": 15_000, "duration_ms": 10_000},
                   {**OVERLAY, "start_ms": 22_000, "duration_ms": 3_000},
                   {**OVERLAY, "start_ms": 19_950, "duration_ms": 1_000}],
        "texts": [TEXT, {**TEXT, "text": "AKHIR", "start_ms": 25_000, "duration_ms": 5_000}]})
    lid = save(api).json()["id"]
    body = apply(api, 20, lid).json()  # Klip 20: 20 dtk
    layers = body["clip"]["layers"]
    assert [(x["start_ms"], x["duration_ms"]) for x in layers] == [(0, None), (15_000, 5_000)]
    assert [t["text"] for t in body["clip"]["texts"]] == ["JUDUL"]
    assert body["warnings"] == ["2 lapisan di luar durasi klip tidak dipasang.",
                                "1 teks di luar durasi klip tidak dipasang."]


def test_apply_to_stream_only_candidate_approved(api, db):
    arrange(api, db)
    lid = save(api).json()["id"]
    body = apply(api, 13, lid, to_stream=True).json()
    assert body["affected_clip_ids"] == [10, 11]
    rows = dict(q(db, "SELECT id, (SELECT count(*) FROM clip_texts t WHERE t.clip_id = c.id) "
                      "FROM clips c"))
    assert rows == {10: 1, 11: 1, 12: 0, 13: 1, 14: 0, 20: 0}


def test_apply_rendering_locked_and_rendered_to_approved(api, db):
    arrange(api, db)
    lid = save(api).json()["id"]
    r = apply(api, 14, lid)
    assert r.status_code == 409
    assert r.json()["error"]["message"] == "Klip sedang dirender. Tunggu sampai selesai."
    assert apply(api, 13, lid).json()["clip"]["status"] == "approved"
    assert apply(api, 20, 999).status_code == 404
    assert apply(api, 999, lid).status_code == 404


def test_apply_without_regions_clears_override(api, db):
    lid = save(api, "Crop", clip_id=20).json()["id"]  # center_crop tanpa region
    arrange(api, db)
    clip = apply(api, 10, lid).json()["clip"]
    assert clip["layout_preset"]["code"] == "center_crop"
    assert q(db, "SELECT count(*) FROM cam_regions WHERE clip_id = 10")[0][0] == 0
    assert clip["layers"] == [] and clip["texts"] == []


def test_deleted_style_keeps_target_style(api, db):
    r = api.post("/api/v1/subtitle-styles", json={"source_style_id": 1, "name": "Gaya Sementara"})
    assert r.status_code == 201, r.text
    sid = r.json()["id"]
    api.patch("/api/v1/clips/10", json={"subtitle_style_id": sid})
    lid = save(api).json()["id"]
    api.patch("/api/v1/clips/10", json={"subtitle_style_id": 1})
    assert api.delete(f"/api/v1/subtitle-styles/{sid}").status_code == 200
    assert api.get("/api/v1/saved-layouts").json()["items"][0]["subtitle_style_id"] is None
    assert apply(api, 20, lid).json()["clip"]["subtitle_style_id"] == 1


def test_asset_used_by_layout_cannot_be_deleted(api, db):
    arrange(api, db)
    save(api)
    r = api.delete("/api/v1/assets/1")
    assert r.status_code == 409
    assert r.json()["error"]["message"] == (
        "File masih dipakai di 1 klip dan 1 layout tersimpan. Lepas dari klip itu serta hapus atau "
        "timpa layout itu dulu.")
    api.put("/api/v1/clips/10/edit", json={"layers": [], "source_volume_pct": 100})
    assert api.delete("/api/v1/assets/1").json()["error"]["message"] == (
        "File masih dipakai di 1 layout tersimpan. Hapus atau timpa layout itu dulu.")
    item = next(a for a in api.get("/api/v1/assets").json()["items"] if a["id"] == 1)
    assert (item["used_count"], item["saved_layout_count"]) == (0, 1)


def test_apply_to_clip_without_overrides_keeps_full_shape(api, db):
    arrange(api, db)
    lid = save(api).json()["id"]
    assert q(db, "SELECT subtitle_overrides FROM clips WHERE id = 20")[0][0] is None
    clip = apply(api, 20, lid).json()["clip"]
    assert clip["subtitle_overrides"] == {"words": {}, "line_breaks_after_word_ids": [],
                                          "position_y_pct": 40, "enabled": False}


def test_name_unique_for_non_ascii_case(api, db):
    assert save(api, "Égal").status_code == 201
    r = save(api, "Égal")
    assert r.status_code == 409 and r.json()["error"]["message"] == "Nama layout sudah dipakai."


CROP = {"x": 0.25, "y": 0.25, "w": 0.5, "h": 0.5}
MSG_ASPECT_SKIPPED = ("Rasio & area tampil tidak diterapkan ke 1 klip karena video sumbernya "
                      "sudah dihapus.")


def set_sizes(engine, **sizes):
    with engine.begin() as conn:
        for sid, (w, h) in sizes.items():
            conn.execute(text("UPDATE source_streams SET video_width = :w, video_height = :h "
                              "WHERE id = :s"), {"w": w, "h": h, "s": int(sid[1:])})


def make_16x9(api, clip_id=10, crop=CROP):
    r = api.patch(f"/api/v1/clips/{clip_id}", json={"aspect_ratio": "16:9", "frame_crop": crop})
    assert r.status_code == 200, r.text


def test_saved_layout_keeps_aspect_and_crop(api, db):
    set_sizes(db, s1=(1920, 1080), s2=(1920, 1080))
    make_16x9(api)
    saved = save(api).json()
    assert saved["aspect_ratio"] == "16:9" and saved["frame_crop"] == CROP
    r = apply(api, 20, saved["id"])
    assert r.status_code == 200, r.text
    assert r.json()["warnings"] == []
    assert q(db, "SELECT aspect_ratio, json(frame_crop) FROM clips WHERE id = 20")[0] == (
        "16:9", '{"x":0.25,"y":0.25,"w":0.5,"h":0.5}')


def test_saved_layout_refits_crop_for_other_source_size(api, db):
    from klipin.layout import frame_crop
    set_sizes(db, s1=(1920, 1080), s2=(1280, 1024))
    make_16x9(api)
    assert apply(api, 20, save(api).json()["id"]).status_code == 200
    detail = api.get("/api/v1/clips/20").json()
    assert detail["aspect_ratio"] == "16:9"
    assert frame_crop.check(detail["frame_crop"], 1280, 1024) is None


def test_saved_layout_skips_aspect_when_source_deleted(api, db):
    arrange(api, db)
    make_16x9(api)
    lid = save(api).json()["id"]
    with db.begin() as conn:
        conn.execute(text("UPDATE source_streams SET source_deleted_at = '2026-12-10T00:00:00Z' "
                          "WHERE id = 2"))
    r = apply(api, 20, lid)
    assert r.status_code == 200, r.text
    assert MSG_ASPECT_SKIPPED in r.json()["warnings"]
    assert q(db, "SELECT aspect_ratio, frame_crop, layout_preset_id FROM clips WHERE id = 20")[0] \
        == ("9:16", None, preset_id(db, "gaming"))
    assert q(db, "SELECT count(*) FROM clip_texts WHERE clip_id = 20")[0][0] == 1


def test_old_saved_layout_applies_as_9x16(api, db):
    lid = save(api).json()["id"]  # Klip 10 bawaan: 9:16 tanpa crop
    make_16x9(api, clip_id=20)
    assert apply(api, 20, lid).status_code == 200
    assert q(db, "SELECT aspect_ratio, frame_crop FROM clips WHERE id = 20")[0] == ("9:16", None)
