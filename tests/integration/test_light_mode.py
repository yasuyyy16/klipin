"""Pengujian integrasi Mode Ringan (`light_mode=True`): analisis audio saja + unduh potongan per klip."""

import json
import subprocess
import time
from dataclasses import replace
from pathlib import Path

from sqlalchemy import text

from klipin import secrets, streams
from klipin.media import fake as fake_media
from klipin.media import probe, slices, ytdlp
from klipin.worker.loop import Worker


def _q(engine, sql: str, **params):
    with engine.connect() as conn:
        return conn.execute(text(sql), params).all()


def _run_until_idle(engine, timeout: float = 60.0) -> None:
    worker = Worker(engine)
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        worker.tick()
        with engine.connect() as conn:
            busy = conn.execute(
                text("SELECT count(*) FROM jobs WHERE status IN ('queued', 'running')")
            ).scalar()
        if not busy and not worker.active:
            return
        time.sleep(0.02)
    raise AssertionError("Worker pipeline tidak selesai sebelum batas waktu.")


def _ffprobe_json(path: Path) -> dict:
    raw = subprocess.run(
        [
            probe.ffprobe_bin(),
            "-v",
            "error",
            "-show_entries",
            "format=duration:stream=codec_type,codec_name,width,height",
            "-of",
            "json",
            str(path),
        ],
        capture_output=True,
        text=True,
        check=True,
    ).stdout
    return json.loads(raw)


def test_light_mode_disk_check_uses_audio_estimate(api, monkeypatch):
    orig_inspect = fake_media.inspect

    def _fake_inspect(url: str) -> ytdlp.InspectResult:
        return replace(
            orig_inspect(url),
            estimated_size_bytes=10_000_000_000,
            estimated_audio_bytes=5_000_000,
        )

    monkeypatch.setattr(fake_media, "inspect", _fake_inspect)
    monkeypatch.setattr(streams, "disk_free_bytes", lambda _p: 100_000_000)

    full_vod = api.post(
        "/api/v1/streams",
        json={"url": "https://youtu.be/disk_light", "mode": "vod", "light_mode": False},
    )
    assert full_vod.status_code == 409
    assert full_vod.json()["error"]["code"] == "INSUFFICIENT_DISK"

    light_vod = api.post(
        "/api/v1/streams",
        json={"url": "https://youtu.be/disk_light", "mode": "vod", "light_mode": True},
    )
    assert light_vod.status_code == 201
    body = light_vod.json()
    assert body["stream"]["status"] == "queued"
    assert body["job"]["job_type"] == "download"


def test_light_mode_detect_layout_remote_failure_falls_back_to_center_crop(
    api, engine, home, monkeypatch
):
    secrets.set_secret("transcriber_api_key", "kunci-uji")
    monkeypatch.setattr(
        slices,
        "remote_frame_jpeg",
        lambda *_a, **_kw: (_ for _ in ()).throw(RuntimeError("remote offline")),
    )

    resp = api.post(
        "/api/v1/streams",
        json={"url": "https://youtu.be/light_fallback", "mode": "vod", "light_mode": True},
    )
    assert resp.status_code == 201
    stream_id = resp.json()["stream"]["id"]

    _run_until_idle(engine)

    detail = api.get(f"/api/v1/streams/{stream_id}").json()
    assert detail["status"] == "ready"
    assert detail["audio_only"] is True
    assert detail["suggested_layout_preset"]["code"] == "center_crop"


def test_light_mode_end_to_end_pipeline_preview_render_and_storage_cleanup(
    api, engine, home
):
    secrets.set_secret("transcriber_api_key", "kunci-uji")
    secrets.set_secret("llm_api_key", "kunci-llm")
    # pastikan ada kandidat: ambang skor & ambang Skor LLM (#83) dimatikan
    assert api.patch("/api/v1/settings",
                     json={"score_min_threshold": 0, "score_llm_min": None}).status_code == 200

    create = api.post(
        "/api/v1/streams",
        json={"url": "https://www.youtube.com/watch?v=lighte2e01", "mode": "vod", "light_mode": True},
    )
    assert create.status_code == 201
    stream_id = create.json()["stream"]["id"]

    _run_until_idle(engine)

    sdir = home / "streams" / str(stream_id)
    assert (sdir / "source_audio.m4a").is_file()
    assert not (sdir / "source.mp4").exists()

    detail = api.get(f"/api/v1/streams/{stream_id}").json()
    assert detail["status"] == "ready"
    assert detail["audio_only"] is True

    frame = api.get(f"/api/v1/media/streams/{stream_id}/frame", params={"t_ms": 1000, "w": 320})
    assert frame.status_code == 200
    assert frame.headers["content-type"] == "image/jpeg"
    assert frame.content[:2] == b"\xff\xd8"

    clips_resp = api.get(f"/api/v1/streams/{stream_id}/clips")
    assert clips_resp.status_code == 200
    items = clips_resp.json()["items"]
    assert len(items) >= 1
    clip = items[0]
    cid = clip["id"]

    approve = api.post(f"/api/v1/clips/{cid}/approve")
    assert approve.status_code == 200 and approve.json()["status"] == "approved"

    prep = api.post(
        f"/api/v1/clips/{cid}/prepare-preview",
        json={"start_ms": clip["start_ms"], "end_ms": clip["end_ms"]},
    )
    assert prep.status_code == 200
    prep_body = prep.json()
    assert prep_body["audio_only"] is True
    expected_url = (
        f"/api/v1/media/clips/{cid}/source"
        f"?start_ms={prep_body['slice_start_ms']}&end_ms={prep_body['slice_end_ms']}"
    )
    assert prep_body["url"] == expected_url

    slice_files = list((sdir / "slices").glob("slice_*.mp4"))
    assert len(slice_files) == 1

    src_resp = api.get(prep_body["url"])
    assert src_resp.status_code == 200
    assert src_resp.headers["content-type"] == "video/mp4"
    assert len(src_resp.content) == slice_files[0].stat().st_size

    part_resp = api.get(
        prep_body["url"],
        headers={"Range": "bytes=0-99"},
    )
    assert part_resp.status_code == 206
    assert len(part_resp.content) == 100

    detail_with_slice = api.get(f"/api/v1/streams/{stream_id}").json()
    assert detail_with_slice["storage"]["source_bytes"] >= slice_files[0].stat().st_size

    preview_job = api.post(
        f"/api/v1/clips/{cid}/preview-render",
        json={"at_ms": clip["start_ms"]},
    )
    assert preview_job.status_code == 202
    _run_until_idle(engine)

    preview_mp4 = sdir / "previews" / f"clip_{cid}.mp4"
    assert preview_mp4.is_file()
    p_info = _ffprobe_json(preview_mp4)
    p_v = next(s for s in p_info["streams"] if s["codec_type"] == "video")
    p_a = next(s for s in p_info["streams"] if s["codec_type"] == "audio")
    assert (p_v["width"], p_v["height"]) == (1080, 1920)
    assert p_v["codec_name"] == "h264" and p_a["codec_name"] == "aac"
    assert abs(float(p_info["format"]["duration"]) - 5.0) <= 0.2

    final_job = api.post(f"/api/v1/clips/{cid}/render")
    assert final_job.status_code == 202
    _run_until_idle(engine)

    rendered_detail = api.get(f"/api/v1/clips/{cid}").json()
    assert rendered_detail["status"] == "rendered"
    assert rendered_detail["render_manifest"]["manifest_version"] == 1
    out_row = _q(engine, "SELECT output_video_path, output_srt_path FROM clips WHERE id = :c", c=cid)[0]
    out_mp4, out_srt = Path(out_row[0]), Path(out_row[1])
    assert out_mp4.is_file() and out_srt.is_file()
    f_info = _ffprobe_json(out_mp4)
    f_v = next(s for s in f_info["streams"] if s["codec_type"] == "video")
    assert (f_v["width"], f_v["height"]) == (1080, 1920)
    assert not (sdir / "source.mp4").exists()

    deleted = api.delete(f"/api/v1/streams/{stream_id}/source-video", params={"confirm": "true"})
    assert deleted.status_code == 200
    assert not (sdir / "source_audio.m4a").exists()
    assert not (sdir / "slices").exists()
    assert out_mp4.is_file()
