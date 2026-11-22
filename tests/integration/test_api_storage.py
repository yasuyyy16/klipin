"""T-055: manajemen penyimpanan (DELETE source-video, DELETE stream, cleanup setelah ready). TC-048."""

from types import SimpleNamespace

from sqlalchemy import text

from klipin.worker import pipeline


def _q(engine, sql, **params):
    with engine.connect() as conn:
        return conn.execute(text(sql), params).all()


def test_tc048_delete_source_video_preview_confirm_and_render_blocked(api, engine, home):
    sdir = home / "streams" / "1"
    sdir.mkdir(parents=True)
    source_mp4 = sdir / "source.mp4"
    source_mp4.write_bytes(b"v" * 4096)
    audio_dir = sdir / "audio"
    audio_dir.mkdir()
    audio_chunk = audio_dir / "chunk_0000000000.flac"
    audio_chunk.write_bytes(b"a" * 512)

    out_dir = home / "output"
    out_dir.mkdir(parents=True)
    rendered_mp4 = out_dir / "2026-11-22_kanal_klip.mp4"
    rendered_mp4.write_bytes(b"r" * 1024)

    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO source_streams (id, source_type, platform, source_url, title, status, "
                "video_path, duration_ms) VALUES (1, 'vod_url', 'youtube', 'https://youtu.be/s1', "
                "'Stream Uji', 'ready', :v, 180000)"
            ),
            {"v": str(source_mp4)},
        )
        conn.execute(
            text(
                "INSERT INTO transcription_chunks (source_stream_id, chunk_index, start_ms, end_ms, "
                "status, audio_path) VALUES (1, 0, 0, 180000, 'done', :a)"
            ),
            {"a": str(audio_chunk)},
        )
        for cid, a, b in ((10, 0, 30_000), (11, 40_000, 70_000), (12, 80_000, 110_000)):
            conn.execute(
                text(
                    "INSERT INTO clips (id, source_stream_id, origin, status, start_ms, end_ms, "
                    "layout_preset_id, subtitle_style_id, title) "
                    "VALUES (:id, 1, 'auto', 'approved', :a, :b, 1, 1, 'Klip Approved')"
                ),
                {"id": cid, "a": a, "b": b},
            )
        conn.execute(
            text(
                "INSERT INTO clips (id, source_stream_id, origin, status, start_ms, end_ms, "
                "layout_preset_id, subtitle_style_id, output_video_path, rendered_at, "
                "render_manifest, title) "
                "VALUES (13, 1, 'auto', 'rendered', 120000, 150000, 1, 1, :out, "
                "'2026-11-22T00:00:00Z', :rm, 'Klip Rendered')"
            ),
            {"out": str(rendered_mp4), "rm": '{"manifest_version":1}'},
        )

    # 1) Pratinjau dampak tanpa confirm=true
    preview = api.delete("/api/v1/streams/1/source-video")
    assert preview.status_code == 200
    pbody = preview.json()
    assert pbody["unrendered_approved_clips"] == 3
    assert pbody["bytes_to_free"] == 4096 + 512
    assert pbody["already_deleted"] is False
    assert source_mp4.is_file()

    # 2) Konfirmasi hapus video sumber
    deleted = api.delete("/api/v1/streams/1/source-video", params={"confirm": "true"})
    assert deleted.status_code == 200
    assert deleted.json()["bytes_freed"] == 4096 + 512
    assert not source_mp4.exists()
    assert not audio_dir.exists()
    assert rendered_mp4.is_file()  # file render di folder output tetap aman

    vpath, deleted_at = _q(
        engine, "SELECT video_path, source_deleted_at FROM source_streams WHERE id = 1"
    )[0]
    assert vpath is None and deleted_at is not None
    assert _q(engine, "SELECT audio_path FROM transcription_chunks WHERE source_stream_id = 1") == [(None,)]

    detail = api.get("/api/v1/streams/1").json()
    assert detail["storage"]["source_deleted"] is True
    assert detail["storage"]["source_bytes"] == 0
    assert detail["storage"]["rendered_bytes"] == 1024

    # 3) Mencoba render Klip approved sesudahnya ditolak 409 SOURCE_DELETED
    r_render = api.post("/api/v1/clips/10/render")
    assert r_render.status_code == 409
    assert r_render.json()["error"]["code"] == "SOURCE_DELETED"


def test_delete_source_video_preserves_external_local_file(api, engine, tmp_path):
    external = tmp_path / "rekaman_asli.mp4"
    external.write_bytes(b"e" * 2048)

    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO source_streams (id, source_type, platform, title, status, "
                "video_path, duration_ms) VALUES (1, 'local_file', 'local', 'Lokal', 'ready', :v, 30000)"
            ),
            {"v": str(external)},
        )

    preview = api.delete("/api/v1/streams/1/source-video")
    assert preview.status_code == 200
    assert preview.json()["bytes_to_free"] == 0

    confirm = api.delete("/api/v1/streams/1/source-video", params={"confirm": "true"})
    assert confirm.status_code == 200
    assert confirm.json()["bytes_freed"] == 0
    assert external.is_file()  # file asli milik pengguna di luar KLIPIN_HOME tidak dihapus
    assert _q(engine, "SELECT video_path, source_deleted_at IS NOT NULL FROM source_streams WHERE id = 1") == [
        (None, 1)
    ]


def test_delete_stream_guards_cascade_and_preserves_output(api, engine, home):
    sdir = home / "streams" / "1"
    sdir.mkdir(parents=True)
    source_mp4 = sdir / "source.mp4"
    source_mp4.write_bytes(b"x" * 3000)

    out_dir = home / "output"
    out_dir.mkdir(parents=True)
    rendered_mp4 = out_dir / "klip_aman.mp4"
    rendered_mp4.write_bytes(b"y" * 1200)

    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO source_streams (id, source_type, platform, source_url, title, status, "
                "video_path, duration_ms) VALUES (1, 'vod_url', 'youtube', 'https://youtu.be/d1', "
                "'Stream Hapus', 'ready', :v, 60000)"
            ),
            {"v": str(source_mp4)},
        )
        conn.execute(
            text(
                "INSERT INTO clips (id, source_stream_id, origin, status, start_ms, end_ms, "
                "layout_preset_id, subtitle_style_id, output_video_path, rendered_at, render_manifest) "
                "VALUES (20, 1, 'auto', 'rendered', 0, 30000, 1, 1, :out, '2026-11-22T00:00:00Z', :rm)"
            ),
            {"out": str(rendered_mp4), "rm": '{"manifest_version":1}'},
        )
        conn.execute(
            text(
                "INSERT INTO jobs (id, job_type, status, source_stream_id, clip_id) "
                "VALUES (50, 'render', 'running', 1, 20)"
            )
        )

    # Tanpa confirm=true -> 400
    assert api.delete("/api/v1/streams/1").status_code == 400

    # Saat ada Job running -> 409 INVALID_STATE pada keduanya
    assert api.delete("/api/v1/streams/1/source-video").status_code == 409
    assert api.delete("/api/v1/streams/1", params={"confirm": "true"}).status_code == 409

    # Setelah Job selesai -> DELETE /streams/1?confirm=true sukses & CASCADE
    with engine.begin() as conn:
        conn.execute(text("UPDATE jobs SET status = 'succeeded' WHERE id = 50"))

    res = api.delete("/api/v1/streams/1", params={"confirm": "true"})
    assert res.status_code == 200
    assert res.json()["bytes_freed"] == 3000
    assert not sdir.exists()
    assert rendered_mp4.is_file()  # file di folder output tetap aman
    assert _q(engine, "SELECT count(*) FROM source_streams WHERE id = 1") == [(0,)]
    assert _q(engine, "SELECT count(*) FROM clips WHERE source_stream_id = 1") == [(0,)]
    assert _q(engine, "SELECT count(*) FROM jobs WHERE source_stream_id = 1") == [(0,)]


def test_ready_transition_cleans_audio_chunks_and_frames(engine, home):
    sdir = home / "streams" / "1"
    (sdir / "audio").mkdir(parents=True)
    (sdir / "frames").mkdir(parents=True)
    chunk_flac = sdir / "audio" / "chunk_0000000000.flac"
    chunk_flac.write_bytes(b"f" * 1000)
    (sdir / "frames" / "frame_001.jpg").write_bytes(b"j" * 500)

    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO source_streams (id, source_type, platform, title, status, duration_ms) "
                "VALUES (1, 'local_file', 'local', 'S', 'processing', 30000)"
            )
        )
        conn.execute(
            text(
                "INSERT INTO transcription_chunks (source_stream_id, chunk_index, start_ms, end_ms, "
                "status, audio_path) VALUES (1, 0, 0, 30000, 'done', :a)"
            ),
            {"a": str(chunk_flac)},
        )
        conn.execute(
            text(
                "INSERT INTO jobs (id, job_type, status, source_stream_id) "
                "VALUES (1, 'detect_layout', 'succeeded', 1), "
                "(2, 'score_highlights', 'succeeded', 1)"
            )
        )
        pipeline.on_success(
            conn,
            SimpleNamespace(
                id=2,
                job_type="score_highlights",
                source_stream_id=1,
                scope_start_ms=None,
                clip_id=None,
                purpose="final",
            ),
        )

    assert _q(engine, "SELECT status FROM source_streams WHERE id = 1") == [("ready",)]
    assert not (sdir / "audio").exists()
    assert not (sdir / "frames").exists()
    assert _q(engine, "SELECT audio_path FROM transcription_chunks WHERE source_stream_id = 1") == [(None,)]


def test_stream_summary_includes_live_segments_bytes(api, engine, home):
    seg_dir = home / "streams" / "1" / "segments"
    seg_dir.mkdir(parents=True)
    (seg_dir / "000000.ts").write_bytes(b"s" * 2500)

    with engine.begin() as conn:
        conn.execute(
            text(
                "INSERT INTO source_streams (id, source_type, platform, source_url, title, status, "
                "duration_ms) VALUES (1, 'live_url', 'youtube', 'https://youtube.com/live/s', "
                "'Live', 'recording', 10000)"
            )
        )

    items = api.get("/api/v1/streams").json()["items"]
    assert items[0]["storage"]["source_bytes"] == 2500
    assert items[0]["storage"]["source_deleted"] is False
