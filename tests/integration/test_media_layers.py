"""FR-028: pustaka file media, lapisan edit per Klip, dan render komposit."""

import subprocess
from pathlib import Path

import numpy as np
import pytest
from sqlalchemy import text

from klipin.media import composite, probe
from klipin.worker.loop import claim, run_job
from tests.conftest import TOKEN
from tests.integration.test_render_handler import ffprobe_json, q, setup_stream  # noqa: F401


def ff(*args: str) -> None:
    subprocess.run([probe.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y", *args],
                   check=True)


@pytest.fixture(scope="module")
def media(tmp_path_factory) -> dict[str, Path]:
    d = tmp_path_factory.mktemp("media")
    ff("-f", "lavfi", "-i", "color=c=red:s=400x400", "-frames:v", "1", str(d / "merah.png"))
    ff("-f", "lavfi", "-i", "sine=frequency=440:duration=2", str(d / "nada.wav"))
    ff("-f", "lavfi", "-i", "color=c=blue:s=320x240:r=30:d=3", "-f", "lavfi", "-i",
       "sine=frequency=880:duration=3", "-shortest", "-c:v", "libx264", "-pix_fmt", "yuv420p",
       "-c:a", "aac", str(d / "biru.mp4"))
    return {name: d / name for name in ("merah.png", "nada.wav", "biru.mp4")}


def upload(api, name: str, data: bytes):
    return api.post("/api/v1/assets", params={"name": name}, content=data,
                    headers={"Content-Type": "application/octet-stream"})


@pytest.fixture
def library(api, media) -> dict[str, int]:
    ids = {}
    for name, path in media.items():
        r = upload(api, name, path.read_bytes())
        assert r.status_code == 201, r.text
        ids[name] = r.json()["id"]
    return ids


def put_layers(api, clip_id: int, layers: list[dict], volume: int = 100):
    return api.put(f"/api/v1/clips/{clip_id}/edit",
                   json={"layers": layers, "source_volume_pct": volume})


def pixel(video: Path, at_s: float, x: int = 540, y: int = 960) -> tuple[int, int, int]:
    raw = subprocess.run(
        [probe.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-ss", str(at_s), "-i",
         str(video), "-frames:v", "1", "-vf", f"crop=2:2:{x}:{y}", "-f", "rawvideo",
         "-pix_fmt", "rgb24", "-"], capture_output=True, check=True).stdout
    return tuple(raw[:3])


def peak(video: Path, at_s: float, length_s: float = 0.5) -> float:
    raw = subprocess.run(
        [probe.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-ss", str(at_s), "-t",
         str(length_s), "-i", str(video), "-vn", "-ac", "1", "-ar", "8000", "-f", "s16le", "-"],
        capture_output=True, check=True).stdout
    samples = np.frombuffer(raw, dtype=np.int16)
    return float(np.abs(samples.astype(np.int32)).max()) / 32768 if samples.size else 0.0


def is_red(rgb) -> bool:
    return rgb[0] > 180 and rgb[1] < 80 and rgb[2] < 80


def is_blue(rgb) -> bool:
    return rgb[2] > 180 and rgb[0] < 80 and rgb[1] < 80


def test_upload_list_and_serve(api, media, library, home):
    items = {a["name"]: a for a in api.get("/api/v1/assets").json()["items"]}
    assert {a["kind"] for a in items.values()} == {"image", "audio", "video"}
    assert items["biru.mp4"]["has_audio"] and items["biru.mp4"]["duration_ms"] >= 2900
    stored = home / "assets" / f"{library['merah.png']}.png"
    assert stored.read_bytes() == media["merah.png"].read_bytes()
    r = api.get(f"/api/v1/media/assets/{library['merah.png']}?t={TOKEN}",
                headers={"X-Klipin-Token": ""})
    assert r.status_code == 200 and r.headers["content-type"] == "image/png"
    assert r.headers["x-content-type-options"] == "nosniff"


def test_upload_requires_token(api):
    r = api.post("/api/v1/assets", params={"name": "a.png"}, content=b"x",
                 headers={"X-Klipin-Token": ""})
    assert r.status_code == 403


def test_upload_name_never_becomes_path(api, media, home):
    r = upload(api, "../../jahat.png", media["merah.png"].read_bytes())
    assert r.status_code == 201 and r.json()["name"] == "jahat.png"
    assert [p.name for p in (home / "assets").iterdir()] == [f"{r.json()['id']}.png"]


@pytest.mark.parametrize(("name", "data"), [
    ("skrip.exe", b"MZ"),
    ("gambar.svg", b"<svg/>"),
    ("kosong.png", b""),
    ("rusak.mp4", b"bukan video"),
    # playlist yang menyamar sebagai video tidak boleh diterima FFmpeg
    ("playlist.mp4", b"#EXTM3U\n#EXT-X-TARGETDURATION:1\n#EXTINF:1,\nfile:///etc/passwd\n"),
])
def test_upload_rejects_bad_files(api, home, name, data):
    r = upload(api, name, data)
    assert r.status_code == 400 and r.json()["error"]["code"] == "VALIDATION_ERROR"
    assert api.get("/api/v1/assets").json()["items"] == []
    folder = home / "assets"
    assert not folder.exists() or list(folder.iterdir()) == []


def test_upload_rejects_oversize(api, monkeypatch, home):
    from klipin import assets

    monkeypatch.setitem(assets.MAX_BYTES, "image", 10)
    r = upload(api, "besar.png", b"x" * 11)
    assert r.status_code == 400 and "maksimal" in r.json()["error"]["message"]
    assert list((home / "assets").iterdir()) == []


def test_asset_thumbnails_frame_and_waveform(api, library, home):
    video, sound, image = library["biru.mp4"], library["nada.wav"], library["merah.png"]
    r = api.get(f"/api/v1/media/assets/{video}/frame?t_ms=1500&w=120&t={TOKEN}",
                headers={"X-Klipin-Token": ""})
    assert r.status_code == 200 and r.headers["content-type"] == "image/jpeg"
    assert r.content[:2] == b"\xff\xd8"
    # waktu melewati ujung file tetap menghasilkan frame terakhir
    assert api.get(f"/api/v1/media/assets/{video}/frame?t_ms=99999").status_code == 200
    assert api.get(f"/api/v1/media/assets/{image}/frame").status_code == 400

    wave = api.get(f"/api/v1/assets/{sound}/waveform?points=50").json()
    assert len(wave["peaks"]) == 50 and max(wave["peaks"]) > 0.1  # sine lavfi = amplitudo 1/8
    assert wave["to_ms"] <= 2100  # dipangkas ke durasi file
    assert api.get(f"/api/v1/assets/{video}/waveform?from_ms=500&to_ms=1500").status_code == 200
    assert api.get(f"/api/v1/assets/{image}/waveform").status_code == 409
    assert api.get(f"/api/v1/assets/{sound}/waveform?from_ms=5000").status_code == 400

    cache = home / "assets" / "cache" / str(sound)
    assert any(cache.iterdir())
    assert api.delete(f"/api/v1/assets/{sound}").status_code == 200
    assert not cache.exists()


def test_layer_rules_and_delete_in_use(api, setup_stream, library):  # noqa: F811
    image, sound = library["merah.png"], library["nada.wav"]
    for bad in (
        [{"asset_id": sound, "role": "overlay"}],
        [{"asset_id": image, "role": "audio"}],
        [{"asset_id": image, "role": "intro"}, {"asset_id": image, "role": "intro"}],
        [{"asset_id": 999, "role": "overlay"}],
        [{"asset_id": sound, "role": "audio", "trim_start_ms": 5000}],
        [{"asset_id": image, "role": "overlay", "width_pct": 200}],
    ):
        assert put_layers(api, 3, bad).status_code == 400, bad

    r = put_layers(api, 3, [{"asset_id": image, "role": "overlay", "x_pct": 20}], volume=60)
    assert r.status_code == 200
    body = r.json()
    assert body["source_volume_pct"] == 60 and body["layers"][0]["x_pct"] == 20
    assert body["layers"][0]["asset"]["name"] == "merah.png"
    used = api.delete(f"/api/v1/assets/{image}")
    assert used.status_code == 409 and "1 klip" in used.json()["error"]["message"]
    assert put_layers(api, 3, []).status_code == 200
    assert api.delete(f"/api/v1/assets/{image}").status_code == 200


def test_render_with_all_layer_roles(api, setup_stream, library):  # noqa: F811
    db, _ = setup_stream
    with db.begin() as conn:
        conn.execute(text("UPDATE clips SET start_ms = 0, end_ms = 20000 WHERE id = 3"))
    image, sound, video = library["merah.png"], library["nada.wav"], library["biru.mp4"]
    assert put_layers(api, 3, [
        {"asset_id": image, "role": "overlay", "fit": "full", "start_ms": 5000,
         "duration_ms": 2000},
        {"asset_id": video, "role": "overlay", "start_ms": 10000, "x_pct": 50, "y_pct": 25,
         "width_pct": 60, "volume_pct": 0},
        {"asset_id": sound, "role": "audio", "start_ms": 15000},
        {"asset_id": image, "role": "intro", "duration_ms": 2000},
        {"asset_id": video, "role": "outro"},
    ]).status_code == 200

    assert api.post("/api/v1/clips/3/render").status_code == 202
    run_job(claim(db, heavy=True))
    detail = api.get("/api/v1/clips/3").json()
    assert detail["status"] == "rendered", detail["render_error"]
    assert detail["needs_rerender"] is False
    assert len(detail["render_manifest"]["inputs"]["edit"]["layers"]) == 5

    mp4, srt = (Path(p) for p in q(
        db, "SELECT output_video_path, output_srt_path FROM clips WHERE id = 3")[0])
    info = ffprobe_json(mp4)
    assert {s["codec_type"] for s in info["streams"]} == {"video", "audio"}
    assert abs(float(info["format"]["duration"]) - 25.0) <= 0.2  # 2 intro + 20 + 3 outro
    assert detail["render_manifest"]["output"]["duration_ms"] == 25000
    # dialog unggah memakai durasi file hasil, termasuk intro & outro
    dialog = api.get("/api/v1/clips/3/upload-dialog")
    assert dialog.status_code == 200, dialog.text
    assert dialog.json()["clip"]["duration_ms"] == 25000
    # .srt bergeser selama intro (kata pertama 1,0 dtk → 3,0 dtk)
    assert "00:00:03,000 -->" in srt.read_text(encoding="utf-8")

    assert is_red(pixel(mp4, 1.0))  # intro gambar (contain, di tengah)
    assert is_red(pixel(mp4, 8.0, y=200))  # overlay layar penuh pada 6,0 dtk klip
    assert not is_red(pixel(mp4, 11.0, y=200))  # di luar rentang overlay
    assert is_blue(pixel(mp4, 13.0, y=480))  # overlay video kotak pada y 25%
    assert not is_blue(pixel(mp4, 16.0, y=480))  # video 3 dtk sudah habis
    assert is_blue(pixel(mp4, 23.0))  # outro video

    assert peak(mp4, 8.0) < 0.01  # sumber hening & overlay video dibisukan
    assert peak(mp4, 17.3) > 0.05  # efek suara pada 15 dtk klip
    assert peak(mp4, 23.0) > 0.05  # suara outro

    # mengubah lapisan membuat Klip kembali `approved` dan perlu render ulang
    changed = put_layers(api, 3, []).json()
    assert changed["status"] == "approved" and changed["needs_rerender"] is True


def test_preview_render_with_layers(api, setup_stream, library):  # noqa: F811
    db, _ = setup_stream
    assert put_layers(api, 3, [
        {"asset_id": library["merah.png"], "role": "overlay", "fit": "full", "start_ms": 6000,
         "duration_ms": 4000},
        {"asset_id": library["nada.wav"], "role": "audio", "loop": True},
        {"asset_id": library["merah.png"], "role": "intro"},
    ]).status_code == 200
    r = api.post("/api/v1/clips/3/preview-render", json={"at_ms": 28000})  # 8 dtk dalam klip
    assert r.status_code == 202, r.text
    ctx = claim(db, heavy=False)
    run_job(ctx)
    assert q(db, "SELECT status, error_message FROM jobs WHERE id = :i", i=ctx.id)[0] == (
        "succeeded", None)
    out = next((probe.get_config().klipin_home / "streams" / "1" / "previews").glob("*.mp4"))
    assert abs(float(ffprobe_json(out)["format"]["duration"]) - 5.0) <= 0.2  # tanpa intro
    assert is_red(pixel(out, 0.5, y=200))  # overlay 6–10 dtk terlihat di awal pratinjau
    assert not is_red(pixel(out, 3.5, y=200))
    assert peak(out, 4.0) > 0.05  # musik berulang


def test_clip_without_edits_keeps_old_manifest(api, setup_stream):  # noqa: F811
    from klipin import render_manifest

    db, _ = setup_stream
    with db.connect() as conn:
        assert "edit" not in render_manifest.build_inputs(conn, 3)


def layer(**kw) -> composite.Layer:
    base = {"path": Path("a.mp4"), "kind": "video", "role": "overlay",
            "asset_duration_ms": 3000}
    return composite.Layer(**{**base, **kw})


@pytest.mark.parametrize(("item", "offset", "window", "expected"), [
    (layer(start_ms=1000), 0, 20000, (1000, 3000, 0)),  # sampai file habis
    (layer(start_ms=1000, loop=True), 0, 20000, (1000, 19000, 0)),
    (layer(start_ms=1000, duration_ms=1500, trim_start_ms=500), 0, 20000, (1000, 1500, 500)),
    (layer(start_ms=1000), 2000, 5000, (0, 2000, 1000)),  # jendela pratinjau
    (layer(start_ms=25000), 0, 20000, None),  # di luar Klip setelah di-trim
    (layer(kind="image", asset_duration_ms=None, start_ms=18000), 0, 20000, (18000, 2000, 0)),
])
def test_span_in_window(item, offset, window, expected):
    assert composite.span_in_window(item, 20000, offset, window) == expected


def test_composite_without_source_audio_uses_silence():
    built = composite.build("[0:v]scale=1080:1920[vout]", [], clip_ms=20000, window_ms=20000,
                            main_has_audio=False)
    assert "[0:a]" not in built.filtergraph and "anullsrc" in built.filtergraph
    assert built.total_ms == 20000 and built.input_args == []
