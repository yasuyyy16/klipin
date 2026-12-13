"""Job `render_script`: Naskah → MP4 9:16 + .srt, FFmpeg sungguhan (FR-033, K-99)."""

import itertools
import json
import subprocess
from pathlib import Path

import pytest
from sqlalchemy import text

from klipin import assets
from klipin.config import get_config
from klipin.media.probe import ffmpeg_bin, ffprobe_bin
from klipin.worker.handlers import render_script
from klipin.worker.loop import claim, run_job
from tests.integration.test_job_voice_script import (  # noqa: F401
    URL,
    _llm_key,
    approved,
    make_voice,
    run_next,
)

SOURCES = {
    "lebar.png": ["-f", "lavfi", "-i", "color=c=red:s=1600x900", "-frames:v", "1"],
    "tegak.jpg": ["-f", "lavfi", "-i", "color=c=lime:s=300x1200", "-frames:v", "1"],
    "bening.png": ["-f", "lavfi", "-i", "color=c=blue@0.0:s=400x400,format=rgba", "-frames:v", "1"],
    "pendek.mp4": ["-f", "lavfi", "-i", "color=c=yellow:s=640x360:r=25:d=0.4", "-f", "lavfi", "-i",
                   "sine=d=0.4", "-pix_fmt", "yuv420p"],
    "panjang.mp4": ["-f", "lavfi", "-i", "color=c=magenta:s=360x640:r=60:d=8", "-pix_fmt",
                    "yuv420p"],
}


@pytest.fixture(scope="module")
def files(tmp_path_factory) -> dict[str, Path]:
    folder = tmp_path_factory.mktemp("visual")
    for name, args in SOURCES.items():
        subprocess.run([ffmpeg_bin(), "-v", "error", "-y", *args, str(folder / name)], check=True)
    return {name: folder / name for name in SOURCES}


@pytest.fixture
def library(api, files) -> dict[str, int]:
    ids = {}
    for name, path in files.items():
        r = api.post("/api/v1/assets", params={"name": name}, content=path.read_bytes(),
                     headers={"Content-Type": "application/octet-stream"})
        assert r.status_code == 201, r.text
        ids[name] = r.json()["id"]
    return ids


def ready(api, engine, visuals) -> int:
    script_id = approved(api, [f"Adegan nomor {i}. Selesai." for i in range(len(visuals))])["id"]
    assert make_voice(api, engine, script_id)["status"] == "succeeded"
    for i, asset_id in enumerate(visuals):
        assert api.put(f"{URL}/{script_id}/scenes/{i}/visual",
                       json={"asset_id": asset_id}).status_code == 200
    return script_id


def render(api, engine, script_id):
    resp = api.post(f"{URL}/{script_id}/render")
    assert resp.status_code == 202, resp.text
    return run_next(engine, heavy=True)


def state(api, script_id) -> dict:
    return api.get(f"{URL}/{script_id}/video").json()


def output_path(engine, script_id) -> Path:
    with engine.connect() as conn:
        return Path(conn.execute(text("SELECT output_video_path FROM scripts WHERE id = :i"),
                                 {"i": script_id}).scalar())


def probe(path: Path) -> dict[str, dict]:
    raw = subprocess.run([ffprobe_bin(), "-v", "error", "-count_frames", "-show_streams", "-of",
                          "json", str(path)], capture_output=True, check=True).stdout
    return {s["codec_type"]: s for s in json.loads(raw)["streams"]}


def pixel(path: Path, at_ms: int, x: int, y: int) -> tuple[int, int, int]:
    raw = subprocess.run([ffmpeg_bin(), "-v", "error", "-ss", f"{at_ms / 1000:.3f}", "-i", str(path),
                          "-frames:v", "1", "-vf", f"crop=2:2:{x}:{y},format=rgb24", "-f",
                          "rawvideo", "pipe:1"], capture_output=True, check=True).stdout
    return tuple(raw[:3])


def near(actual, expected) -> bool:
    return all(abs(a - b) < 40 for a, b in zip(actual, expected, strict=True))


def test_video_has_every_scene_in_sync(api, engine, library):
    script_id = ready(api, engine, [library[n] for n in SOURCES])
    job = render(api, engine, script_id)
    assert job["status"] == "succeeded", job["error_message"]
    out = output_path(engine, script_id)
    streams, video = probe(out), state(api, script_id)
    assert (streams["video"]["width"], streams["video"]["height"]) == (1080, 1920)
    assert int(streams["video"]["nb_read_frames"]) == round(video["total_ms"] * 30 / 1000)
    gap = abs(float(streams["video"]["duration"]) - float(streams["audio"]["duration"]))
    assert gap <= 1 / 30
    # pojok layar ikut terisi (tanpa garis hitam), tiap adegan menampilkan filenya sendiri
    colors = [(255, 0, 0), (0, 255, 0), (0, 0, 0), (255, 255, 0), (255, 0, 255)]
    for scene, color in zip(video["scenes"], colors, strict=True):
        for at in (scene["start_ms"] + 50, scene["start_ms"] + scene["duration_ms"] - 80):
            assert near(pixel(out, at, 4, 4), color), (scene["narration"], at)
    assert video["output"]["filename"] == out.name and video["outdated"] is False
    assert not (get_config().klipin_home / "scripts" / str(script_id) / "render").exists()


def test_srt_is_ordered_and_inside_video(api, engine, library):
    script_id = ready(api, engine, [library["lebar.png"], library["tegak.jpg"]])
    render(api, engine, script_id)
    resp = api.get(f"/api/v1/media/scripts/{script_id}/srt")
    assert resp.status_code == 200

    def to_ms(stamp):
        h, m, s = stamp.replace(",", ".").split(":")
        return round((int(h) * 3600 + int(m) * 60 + float(s)) * 1000)

    spans = [tuple(map(to_ms, line.split(" --> "))) for line in resp.text.splitlines()
             if " --> " in line]
    assert spans and all(a < b for a, b in spans)
    assert all(a[1] <= b[0] for a, b in itertools.pairwise(spans))
    assert spans[-1][1] <= state(api, script_id)["total_ms"]
    assert "Adegan nomor 0." in resp.text.replace("\n", " ")


def test_output_can_be_watched_and_downloaded(api, engine, library):
    script_id = ready(api, engine, [library["lebar.png"]])
    url = f"/api/v1/media/scripts/{script_id}/output"
    assert api.get(url).status_code == 404
    render(api, engine, script_id)
    assert api.get(url, headers={"Range": "bytes=0-99"}).status_code == 206
    assert "attachment" in api.get(url, params={"download": 1}).headers["content-disposition"]


def test_render_needs_voice_and_every_visual(api, engine, library):
    script_id = approved(api, ["Satu.", "Dua.", "Tiga."])["id"]
    resp = api.post(f"{URL}/{script_id}/render")
    assert resp.status_code == 409 and "suara" in resp.json()["error"]["message"].lower()
    make_voice(api, engine, script_id)
    api.put(f"{URL}/{script_id}/scenes/1/visual", json={"asset_id": library["lebar.png"]})
    resp = api.post(f"{URL}/{script_id}/render")
    assert resp.status_code == 409 and "adegan 1, 3" in resp.json()["error"]["message"]


def test_missing_file_names_the_scene(api, engine, library):
    script_id = ready(api, engine, [library["lebar.png"], library["tegak.jpg"]])
    assets.file_path(library["tegak.jpg"], "jpg").unlink()
    job = render(api, engine, script_id)
    assert job["status"] == "failed" and "adegan 2" in job["error_message"]
    assert state(api, script_id)["output"] is None


def test_broken_image_explained_without_ffmpeg_text(api, engine, library):
    script_id = ready(api, engine, [library["lebar.png"]])
    path = assets.file_path(library["lebar.png"], "png")
    path.write_bytes(path.read_bytes()[:60])
    job = render(api, engine, script_id)
    assert job["status"] == "failed"
    assert job["error_message"] == render_script.MSG_SCENE.format(1)
    assert job["log_tail"]  # sebab teknisnya tetap bisa dibaca di log Job


def test_changes_mark_video_outdated(api, engine, library):
    script_id = ready(api, engine, [library["lebar.png"]])
    render(api, engine, script_id)
    first = output_path(engine, script_id)
    api.put(f"{URL}/{script_id}/scenes/0/visual", json={"asset_id": library["tegak.jpg"]})
    assert state(api, script_id)["outdated"] is True
    render(api, engine, script_id)
    assert state(api, script_id)["outdated"] is False
    assert output_path(engine, script_id) == first  # render ulang mengganti filenya sendiri
    styles = api.get("/api/v1/subtitle-styles").json()["items"]
    resp = api.patch(f"{URL}/{script_id}/video", json={"subtitle_style_id": styles[-1]["id"]})
    assert resp.status_code == 200 and resp.json()["outdated"] is True
    assert api.patch(f"{URL}/{script_id}/video",
                     json={"subtitle_style_id": 999}).status_code == 404


def test_other_script_never_overwrites(api, engine, library):
    a, b = (ready(api, engine, [library["lebar.png"]]) for _ in range(2))
    render(api, engine, a)
    render(api, engine, b)
    assert output_path(engine, a) != output_path(engine, b)


def test_failed_render_continues_and_keeps_old_video(api, engine, library, monkeypatch):
    script_id = ready(api, engine, [library["lebar.png"]] * 3)
    render(api, engine, script_id)
    old = output_path(engine, script_id).read_bytes()
    api.put(f"{URL}/{script_id}/scenes/2/visual", json={"asset_id": library["tegak.jpg"]})
    real, calls = render_script._run_ffmpeg, []

    def flaky(ctx, args, *rest, **kw):
        calls.append(args)
        if len(calls) == 2:
            raise RuntimeError("FFmpeg berhenti")
        return real(ctx, args, *rest, **kw)

    monkeypatch.setattr(render_script, "_run_ffmpeg", flaky)
    job = render(api, engine, script_id)
    assert job["status"] == "failed"
    assert output_path(engine, script_id).read_bytes() == old
    calls.append(None)  # panggilan berikutnya tidak gagal lagi
    before = len(calls)
    assert api.post(f"/api/v1/jobs/{job['id']}/retry").status_code == 202
    assert run_next(engine, heavy=True)["status"] == "succeeded"
    assert len(calls) - before == 3  # adegan 2 dan 3 + penggabungan; adegan 1 tidak diulang
    assert state(api, script_id)["outdated"] is False


def test_cancel_leaves_no_output(api, engine, library):
    script_id = ready(api, engine, [library["lebar.png"]])
    job_id = api.post(f"{URL}/{script_id}/render").json()["id"]
    ctx = claim(engine, heavy=True)
    api.post(f"/api/v1/jobs/{job_id}/cancel")
    ctx.cancel_event.set()
    run_job(ctx)
    video = state(api, script_id)
    assert video["output"] is None and video["active_job"] is None
    out_dir = get_config().klipin_home / "output" / "faceless"
    assert not out_dir.exists() or list(out_dir.iterdir()) == []
