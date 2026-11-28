"""T-051: handler `record_live`, endpoint live (`POST /streams` mode live, `POST /stop`),
media HLS (`live.m3u8` & segmen .ts), event SSE `live.position` (TC-007, TC-008, NFR-011).
"""

from __future__ import annotations

import json
import subprocess
import threading
import time
from datetime import UTC, datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Self

import pytest
from sqlalchemy import text

from klipin.api.routes.events import ChangeTracker
from klipin.media import fake as fake_media
from klipin.media import ytdlp
from klipin.media.probe import ffmpeg_bin, probe_video
from klipin.worker.handlers import HANDLERS, record_live
from klipin.worker.loop import Worker, claim

FIXTURE_VIDEO = Path(__file__).resolve().parents[1] / "fixtures" / "gaming_facecam_30s.mp4"
LIVE_URL = "https://www.youtube.com/watch?v=liveNOW1234"
TOKEN = "tok-uji-123"


def _build_hls_fixture(hls_dir: Path) -> list[tuple[str, bytes]]:
    hls_dir.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            ffmpeg_bin(),
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-i",
            str(FIXTURE_VIDEO),
            "-c:v",
            "libx264",
            "-preset",
            "ultrafast",
            "-g",
            "30",
            "-c:a",
            "copy",
            "-f",
            "hls",
            "-hls_time",
            "10",
            "-hls_list_size",
            "0",
            str(hls_dir / "src.m3u8"),
        ],
        check=True,
    )
    items: list[tuple[str, bytes]] = []
    for idx in range(3):
        ts = hls_dir / f"src{idx}.ts"
        items.append((ts.name, ts.read_bytes()))
    return items


class LiveHLSServer:
    """Server HTTP HLS lokal yang menayangkan segmen .ts secara bertahap."""

    def __init__(self, segments: list[tuple[str, bytes]]) -> None:
        self.segments = segments
        self.published_count = 1
        self.ended = False
        self.down = False
        server_ref = self

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self) -> None:
                if server_ref.down:
                    self.send_response(503)
                    self.end_headers()
                    return
                if self.path.startswith("/live.m3u8"):
                    lines = [
                        "#EXTM3U",
                        "#EXT-X-VERSION:3",
                        "#EXT-X-TARGETDURATION:10",
                        "#EXT-X-MEDIA-SEQUENCE:0",
                    ]
                    for name, _ in server_ref.segments[: server_ref.published_count]:
                        lines.append("#EXTINF:10.000000,")
                        lines.append(name)
                    if server_ref.ended:
                        lines.append("#EXT-X-ENDLIST")
                    body = ("\n".join(lines) + "\n").encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/vnd.apple.mpegurl")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                    return

                seg_name = self.path.lstrip("/")
                for name, data in server_ref.segments[: server_ref.published_count]:
                    if name == seg_name:
                        self.send_response(200)
                        self.send_header("Content-Type", "video/mp2t")
                        self.send_header("Content-Length", str(len(data)))
                        self.end_headers()
                        self.wfile.write(data)
                        return

                self.send_response(404)
                self.end_headers()

            def log_message(self, format: str, *args) -> None:
                return

        self.httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}/live.m3u8"
        self.thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)

    def __enter__(self) -> Self:
        self.thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture(scope="module")
def hls_segments(tmp_path_factory) -> list[tuple[str, bytes]]:
    return _build_hls_fixture(tmp_path_factory.mktemp("hls_src"))


@pytest.fixture
def live_server(hls_segments, monkeypatch):
    with LiveHLSServer(hls_segments) as srv:
        monkeypatch.setattr(fake_media, "LIVE_MANIFEST_URL", srv.url)
        yield srv


def _wait_until(predicate, timeout: float = 15.0, message: str = "timeout") -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if predicate():
            return
        time.sleep(0.05)
    raise AssertionError(message)


def test_tc007_record_live_segments_hls_sse_and_stop_merges_and_cleans_segments(
    api, engine, home, live_server,
):
    tracker = ChangeTracker(datetime.now(UTC))

    started_at = time.monotonic()
    resp = api.post(
        "/api/v1/streams",
        json={"url": LIVE_URL, "mode": "live", "live_analysis_enabled": True},
    )
    assert resp.status_code == 201
    created = resp.json()
    stream_id = created["stream"]["id"]
    job_id = created["job"]["id"]
    assert created["stream"]["source_type"] == "live_url"
    assert created["stream"]["status"] == "recording"
    assert (created["job"]["job_type"], created["job"]["status"]) == ("record_live", "queued")

    worker = Worker(engine)
    stop_worker = threading.Event()

    def _run_record_worker() -> None:
        while not stop_worker.is_set():
            worker.tick()
            with engine.connect() as conn:
                st = conn.execute(
                    text("SELECT status FROM jobs WHERE id = :id"), {"id": job_id}
                ).scalar_one()
            if st in ("succeeded", "failed", "cancelled") and not worker.active:
                break
            time.sleep(0.05)

    t = threading.Thread(target=_run_record_worker, daemon=True)
    t.start()
    try:
        seg_dir = home / "streams" / str(stream_id) / "segments"
        _wait_until(
            lambda: (seg_dir / "000000.ts").is_file() and (seg_dir / "live.m3u8").is_file(),
            timeout=20.0,
            message="segmen pertama tidak kunjung tersimpan",
        )
        assert time.monotonic() - started_at <= 30.0

        # Playlist & segmen live bisa diputar via media routes dengan ?t={token}.
        m3u8 = api.get(f"/api/v1/media/streams/{stream_id}/live.m3u8?t={TOKEN}")
        assert m3u8.status_code == 200
        assert "application/vnd.apple.mpegurl" in m3u8.headers["content-type"]
        expected_seg_url = f"/api/v1/media/streams/{stream_id}/segments/000000.ts?t={TOKEN}"
        assert expected_seg_url in m3u8.text

        seg_resp = api.get(f"/api/v1/media/streams/{stream_id}/segments/000000.ts?t={TOKEN}")
        assert seg_resp.status_code == 200
        assert "video/mp2t" in seg_resp.headers["content-type"]
        assert len(seg_resp.content) > 1000

        # Path traversal & nama file tidak sah ditolak.
        bad_seg = api.get(f"/api/v1/media/streams/{stream_id}/segments/..%2Fsource.mp4?t={TOKEN}")
        assert bad_seg.status_code == 404

        # Event SSE live.position terkirim saat segmen pertama tercatat.
        with engine.connect() as conn:
            events = tracker.poll(conn, datetime.now(UTC))
        live_events = [data for ev, data in events if ev == "live.position"]
        assert len(live_events) >= 1
        assert live_events[-1]["stream_id"] == stream_id
        assert live_events[-1]["recorded_ms"] >= 9000
        assert live_events[-1]["gap"] is False

        # Publikasikan segmen ke-2 sebelum menghentikan rekaman.
        live_server.published_count = 2
        _wait_until(
            lambda: (seg_dir / "000001.ts").is_file(),
            timeout=15.0,
            message="segmen kedua tidak tercatat",
        )

        # Pengguna menghentikan rekaman -> 202.
        stop_resp = api.post(f"/api/v1/streams/{stream_id}/stop")
        assert stop_resp.status_code == 202
        assert stop_resp.json()["message"] == "Rekaman dihentikan, segmen sedang digabung."

        def _merged() -> bool:
            with engine.connect() as conn:
                row = conn.execute(
                    text("SELECT status FROM source_streams WHERE id = :id"), {"id": stream_id}
                ).first()
                return row is not None and row[0] in ("processing", "ready")

        _wait_until(_merged, timeout=20.0, message="gabung segmen live gagal selesai")
    finally:
        stop_worker.set()
        t.join(timeout=5)

    # Idempoten saat stop dipanggil lagi sesudah status bukan recording -> 200.
    assert api.post(f"/api/v1/streams/{stream_id}/stop").status_code == 200

    # NFR-011: folder segments/ harus kosong setelah digabung.
    assert list((home / "streams" / str(stream_id) / "segments").iterdir()) == []

    source_mp4 = home / "streams" / str(stream_id) / "source.mp4"
    assert source_mp4.is_file()
    info = probe_video(source_mp4)
    assert info.width == 960 and info.height == 540
    assert info.duration_ms is not None and info.duration_ms >= 18_000

    with engine.connect() as conn:
        job_row = conn.execute(
            text("SELECT status, checkpoint FROM jobs WHERE id = :id"), {"id": job_id}
        ).one()
        stream_row = conn.execute(
            text("SELECT status, video_path FROM source_streams WHERE id = :id"), {"id": stream_id}
        ).one()
        next_jobs = {
            t_name
            for (t_name,) in conn.execute(
                text("SELECT job_type FROM jobs WHERE source_stream_id = :id AND id > :jid"),
                {"id": stream_id, "jid": job_id},
            ).all()
        }
    assert job_row[0] == "succeeded"
    assert json.loads(job_row[1])["ended"] is True
    assert stream_row == ("processing", str(source_mp4))
    assert {"detect_layout", "score_highlights"} <= next_jobs


def test_tc008_record_live_reconnects_after_short_outage_and_records_gap(
    api, engine, home, live_server, monkeypatch,
):
    tracker = ChangeTracker(datetime.now(UTC))
    monkeypatch.setitem(
        HANDLERS,
        "record_live",
        lambda c: record_live.run(c, reconnect_timeout_s=15.0, poll_interval_s=0.1),
    )

    resp = api.post("/api/v1/streams", json={"url": LIVE_URL, "mode": "live"})
    assert resp.status_code == 201
    stream_id = resp.json()["stream"]["id"]
    job_id = resp.json()["job"]["id"]

    ctx = claim(engine, heavy=True)
    assert ctx is not None and ctx.id == job_id

    done = threading.Event()
    errors: list[Exception] = []

    def _run_handler() -> None:
        try:
            HANDLERS["record_live"](ctx)
        except Exception as exc:  # noqa: BLE001
            errors.append(exc)
        finally:
            done.set()

    t = threading.Thread(target=_run_handler, daemon=True)
    t.start()

    seg_dir = home / "streams" / str(stream_id) / "segments"
    _wait_until(lambda: (seg_dir / "000000.ts").is_file(), timeout=15.0, message="seg 0 gagal")
    with engine.connect() as conn:
        tracker.poll(conn, datetime.now(UTC))

    # Simulasikan koneksi terputus < 60 detik (~1,5 detik).
    live_server.down = True
    time.sleep(1.5)
    live_server.down = False
    live_server.published_count = 2

    _wait_until(lambda: (seg_dir / "000001.ts").is_file(), timeout=15.0, message="gagal reconnect")

    # SSE live.position setelah sambung ulang menandai gap=True.
    with engine.connect() as conn:
        events = tracker.poll(conn, datetime.now(UTC))
    gap_events = [d for ev, d in events if ev == "live.position" and d["gap"] is True]
    assert len(gap_events) >= 1

    # Akhiri stream via ENDLIST agar selesai alami.
    live_server.ended = True
    assert done.wait(timeout=15.0)
    assert not errors

    with engine.connect() as conn:
        cp = json.loads(
            conn.execute(text("SELECT checkpoint FROM jobs WHERE id = :id"), {"id": job_id}).scalar_one()
        )
        log_tail = conn.execute(
            text("SELECT log_tail FROM jobs WHERE id = :id"), {"id": job_id}
        ).scalar_one()

    assert len(cp["gaps_ms"]) == 1
    assert cp["gaps_ms"][0][1] > cp["gaps_ms"][0][0]
    assert "pulih" in (log_tail or "")
    assert list(seg_dir.iterdir()) == []  # NFR-011
    assert (home / "streams" / str(stream_id) / "source.mp4").is_file()


def test_cancel_running_record_live_acts_as_stop(api, engine, home, live_server, monkeypatch):
    monkeypatch.setitem(
        HANDLERS,
        "record_live",
        lambda c: record_live.run(c, reconnect_timeout_s=10.0, poll_interval_s=0.1),
    )
    resp = api.post("/api/v1/streams", json={"url": LIVE_URL, "mode": "live"})
    assert resp.status_code == 201
    stream_id = resp.json()["stream"]["id"]
    job_id = resp.json()["job"]["id"]

    worker = Worker(engine)
    stop_worker = threading.Event()

    def _run_record_only() -> None:
        while not stop_worker.is_set():
            worker.tick()
            with engine.connect() as conn:
                st = conn.execute(
                    text("SELECT status FROM jobs WHERE id = :id"), {"id": job_id}
                ).scalar_one()
            if st == "succeeded":
                break
            time.sleep(0.05)

    t = threading.Thread(target=_run_record_only, daemon=True)
    t.start()
    try:
        seg_dir = home / "streams" / str(stream_id) / "segments"
        _wait_until(lambda: (seg_dir / "000000.ts").is_file(), timeout=15.0, message="seg 0 gagal")

        cancel_resp = api.post(f"/api/v1/jobs/{job_id}/cancel")
        assert cancel_resp.status_code == 200

        # longgar: concat FFmpeg bisa > 15 dtk saat seluruh suite berjalan bersamaan
        t.join(timeout=60.0)
    finally:
        stop_worker.set()
        t.join(timeout=2)

    with engine.connect() as conn:
        job_status = conn.execute(
            text("SELECT status FROM jobs WHERE id = :id"), {"id": job_id}
        ).scalar_one()
        stream_status = conn.execute(
            text("SELECT status FROM source_streams WHERE id = :id"), {"id": stream_id}
        ).scalar_one()
    assert job_status == "succeeded"
    assert stream_status == "processing"
    assert list((home / "streams" / str(stream_id) / "segments").iterdir()) == []


def test_extract_live_manifest_url_parses_ydl_info():
    class FakeLiveYDL:
        def __init__(self, opts):
            self.opts = opts

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def extract_info(self, url, download):
            assert download is False
            return {"formats": [{"protocol": "m3u8_native", "manifest_url": "https://cdn.example/live.m3u8"}]}

    assert ytdlp.extract_live_manifest_url(LIVE_URL, ydl_cls=FakeLiveYDL) == "https://cdn.example/live.m3u8"
