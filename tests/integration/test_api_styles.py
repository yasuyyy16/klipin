"""T-045: CRUD `/subtitle-styles`, proteksi gaya bawaan, & font bawaan `fonts/`."""

from sqlalchemy import text

from klipin.subtitles import FONTS_DIR, default_fonts_dir


def test_default_font_bundled():
    ttf = FONTS_DIR / "Montserrat.ttf"
    assert default_fonts_dir() == FONTS_DIR
    assert ttf.is_file() and ttf.stat().st_size > 100_000


def test_list_create_duplicate_patch_delete_subtitle_styles(api, engine):
    listed = api.get("/api/v1/subtitle-styles")
    assert listed.status_code == 200
    items = listed.json()["items"]
    assert len(items) == 3
    assert [s["name"] for s in items] == ["Sederhana", "Highlight Kata", "Besar Tengah"]
    assert all(s["is_builtin"] is True for s in items)

    builtin = items[1]  # Highlight Kata
    # Gandakan dari gaya bawaan
    dup = api.post(
        "/api/v1/subtitle-styles",
        json={"name": "Kuning Besar", "source_style_id": builtin["id"], "font_size": 84},
    )
    assert dup.status_code == 201
    created = dup.json()
    assert created["is_builtin"] is False
    assert created["mode"] == "word_highlight"
    assert created["font_size"] == 84
    assert created["highlight_color"] == builtin["highlight_color"]

    # Duplikat nama (tanpa beda huruf) ditolak 409
    clash = api.post("/api/v1/subtitle-styles", json={"name": "kuning besar"})
    assert clash.status_code == 409 and clash.json()["error"]["code"] == "INVALID_STATE"

    # Validasi position_pct 5-95% (02-requirements §3)
    bad_pos = api.post("/api/v1/subtitle-styles", json={"name": "Coba", "position_pct": 99})
    assert bad_pos.status_code == 400
    assert bad_pos.json()["error"]["message"] == "Posisi subtitle harus 5–95%."

    # Gaya bawaan tidak boleh diubah atau dihapus
    patch_builtin = api.patch(
        f"/api/v1/subtitle-styles/{builtin['id']}", json={"font_size": 72}
    )
    assert patch_builtin.status_code == 409
    del_builtin = api.delete(f"/api/v1/subtitle-styles/{builtin['id']}")
    assert del_builtin.status_code == 409

    # Set custom style sebagai default di Pengaturan -> ubah nama ikut perbarui Pengaturan & blokir hapus
    api.patch("/api/v1/settings", json={"default_subtitle_style": "Kuning Besar"})
    patched = api.patch(
        f"/api/v1/subtitle-styles/{created['id']}",
        json={"name": "Kuning Neon", "uppercase": True, "primary_color": "#eeeeee"},
    )
    assert patched.status_code == 200
    assert patched.json()["uppercase"] is True
    assert patched.json()["primary_color"] == "#EEEEEE"
    assert api.get("/api/v1/settings").json()["default_subtitle_style"] == "Kuning Neon"

    del_default = api.delete(f"/api/v1/subtitle-styles/{created['id']}")
    assert del_default.status_code == 409

    # Gaya yang dipakai Klip tidak bisa dihapus
    api.patch("/api/v1/settings", json={"default_subtitle_style": "Highlight Kata"})
    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO source_streams (id, source_type, platform, source_url, title, status) "
                "VALUES (1, 'vod_url', 'youtube', 'https://youtu.be/x', 'S', 'ready')"
            )
        )
        conn.execute(
            text(
                "INSERT INTO clips (id, source_stream_id, origin, status, start_ms, end_ms, "
                "layout_preset_id, subtitle_style_id) VALUES (1, 1, 'auto', 'candidate', 0, 20000, 1, :st)"
            ),
            {"st": created["id"]},
        )
    assert api.delete(f"/api/v1/subtitle-styles/{created['id']}").status_code == 409

    # Setelah tidak dipakai Klip maupun Pengaturan -> bisa dihapus
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM clips WHERE id = 1"))
    assert api.delete(f"/api/v1/subtitle-styles/{created['id']}").json() == {"deleted": True}
    assert api.delete(f"/api/v1/subtitle-styles/{created['id']}").status_code == 404
