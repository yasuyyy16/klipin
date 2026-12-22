"""T-039: handler `score_highlights` (audio & chat fixture asli + FakeJudge) dan rescore. TC-026."""

import itertools
import json
from pathlib import Path

import pytest
from sqlalchemy import text

from klipin import secrets
from klipin.providers.llm import FakeJudge, JudgeUnavailable
from klipin.providers.llm.base import JudgeResult
from klipin.worker.handlers import score_highlights as sh
from klipin.worker.handlers.download import import_chat
from klipin.worker.loop import claim, run_job
from klipin.worker.pipeline import create_job

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
AUDIO = FIXTURES / "audio_25min_scream_at_10.flac"
DURATION = 1_500_000


def q(engine, sql, **params):
    with engine.connect() as conn:
        return conn.execute(text(sql), params).all()


@pytest.fixture
def db(engine, home, memory_keyring):
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO channels (id, platform, external_id, name) "
                          "VALUES (4, 'youtube', 'UC1', 'NamaStreamer')"))
        conn.execute(text(
            "INSERT INTO source_streams (id, channel_id, source_type, platform, source_url, "
            "title, status, video_path, duration_ms, detected_language, has_chat) VALUES "
            "(1, 4, 'vod_url', 'youtube', 'https://youtu.be/x', 'Stream', 'processing', :v, :d, "
            "'id', 1)"), {"v": str(AUDIO), "d": DURATION})
        conn.execute(text(  # satu segmen transkrip di sekitar teriakan untuk prompt LLM
            "INSERT INTO transcription_chunks (id, source_stream_id, chunk_index, start_ms, "
            "end_ms, status) VALUES (1, 1, 0, 0, 1500000, 'done')"))
        conn.execute(text(
            "INSERT INTO transcript_segments (source_stream_id, chunk_id, start_ms, end_ms, "
            "speaker, text) VALUES (1, 1, 599000, 603000, 'S1', 'aaa kaget wkwk')"))
    import_chat(engine, 1, FIXTURES / "live_chat_spike.jsonl")
    return engine


@pytest.fixture
def fake(monkeypatch):
    judge = FakeJudge()
    monkeypatch.setattr(sh, "get_judge", lambda engine: judge)
    return judge


def run_score(engine):
    with engine.begin() as conn:
        create_job(conn, "score_highlights", 1)
    ctx = claim(engine, heavy=True)
    run_job(ctx)
    return q(engine, "SELECT status, error_message, log_tail FROM jobs WHERE id = :i", i=ctx.id)[0]


def clips(engine):
    return q(engine, "SELECT id, origin, status, start_ms, end_ms, score, score_audio, score_chat, "
                     "score_llm, score_partial, category, title, layout_preset_id "
                     "FROM clips ORDER BY score DESC, start_ms")


def test_scores_scream_and_chat_spike_into_top_candidate(db, fake):
    status, error, log = run_score(db)
    assert (status, error) == ("succeeded", None)
    result = clips(db)
    assert 1 <= len(result) <= 3  # 25 menit → BR-006 maks. 3
    top = result[0]
    assert top.origin == "auto" and top.status == "candidate"
    assert abs(top.start_ms - 570_000) <= 30_000  # jendela di sekitar teriakan + lonjakan chat
    # teriakan 10:00–10:03 tercakup salah satu kandidat
    assert any(c.start_ms <= 600_000 and c.end_ms >= 603_000 for c in result)
    assert 15_000 <= top.end_ms - top.start_ms <= 90_000
    assert top.score >= 80 and top.score_audio == 1.0 and top.score_partial == 0
    assert top.score_llm is not None and top.category == "hype"
    assert top.title.startswith("Momen detik")
    # preset: tanpa default Kanal & saran → center_crop
    assert top.layout_preset_id == q(db, "SELECT id FROM layout_presets "
                                         "WHERE code = 'center_crop'")[0][0]
    assert all(c.score >= 40 for c in result)
    windows = q(db, "SELECT count(*), sum(preselected), sum(llm_status = 'done') "
                    "FROM highlight_windows")[0]
    assert windows[0] == 49 and windows[1] == windows[2] == len(set(fake.calls))
    assert "lolos pra-seleksi" in log


def test_prompt_contains_transcript_near_window(db, monkeypatch):
    seen = []

    class Spy(FakeJudge):
        def judge(self, window, *, should_cancel=None):
            seen.append(window)
            return super().judge(window)

    monkeypatch.setattr(sh, "get_judge", lambda engine: Spy())
    run_score(db)
    near = [w for w in seen if w.start_ms == 570_000]
    assert near and near[0].transcript == ["[29.0] S1: aaa kaget wkwk"]
    assert near[0].language == "id"


def test_without_llm_scores_are_partial_with_default_title(db, monkeypatch):
    def unavailable(engine):
        raise JudgeUnavailable("API key LLM belum diisi. Skor memakai Sinyal Audio dan Chat saja.")

    monkeypatch.setattr(sh, "get_judge", unavailable)
    status, _, log = run_score(db)
    assert status == "succeeded"
    assert "API key LLM belum diisi" in log
    top = clips(db)[0]
    assert top.score_partial == 1 and top.score_llm is None and top.category is None
    assert top.title == f"NamaStreamer - {top.start_ms // 60000:02d}:{top.start_ms // 1000 % 60:02d}"


@pytest.mark.parametrize("llm_available", [True, False])
def test_candidates_first_prefers_llm_judged_windows(db, monkeypatch, llm_available):
    """#68: mode kandidat dulu → Klip hanya dari jendela yang dinilai LLM, bila ada."""

    class LowJudge(FakeJudge):  # skor rendah: jendela tetangga tanpa LLM akan mengungguli
        def _respond(self, w):
            return super()._respond(w).model_copy(update={"score": 20})

    def factory(engine):
        if not llm_available:
            raise JudgeUnavailable("LLM mati")
        return LowJudge()

    monkeypatch.setattr(sh, "get_judge", factory)
    with db.begin() as conn:
        create_job(conn, "score_highlights", 1, checkpoint=json.dumps({"phase": "preselect"}))
        # yang diuji di sini aturan #68, jadi ambang Skor LLM (#83) dimatikan dulu
        conn.execute(text("UPDATE settings SET value = 'null' WHERE key = 'score_llm_min'"))
    run_job(claim(db, heavy=True))
    with db.begin() as conn:  # Job transcribe buatan pipeline (checkpoint `ranges`) dianggap sukses
        conn.execute(text("UPDATE jobs SET status = 'succeeded' WHERE job_type = 'transcribe'"))
    assert run_score(db)[0] == "succeeded"

    result = clips(db)
    assert result
    if llm_available:
        assert all(c.score_llm is not None and c.category for c in result)
    else:  # LLM gagal → tetap ada Klip dari Sinyal Audio + Chat
        assert all(c.score_partial == 1 for c in result)

    # #83: dengan ambang Skor LLM 50, jendela yang dinilai 20 tidak jadi kandidat; bila LLM
    # gagal total, Klip parsial tetap dibuat karena aturan hanya berlaku untuk jendela berskor LLM
    with db.begin() as conn:
        conn.execute(text("UPDATE settings SET value = '50' WHERE key = 'score_llm_min'"))
    assert run_score(db)[0] == "succeeded"
    assert (clips(db) == []) is llm_available


def test_candidates_first_replaces_loud_windows_rejected_by_llm(db, monkeypatch):
    """#104: jendela paling ramai yang ditolak LLM diganti jendela berikutnya; BR-006 tetap berlaku."""
    with db.begin() as conn:
        create_job(conn, "score_highlights", 1, checkpoint=json.dumps({"phase": "preselect"}))
    run_job(claim(db, heavy=True))
    with db.begin() as conn:
        conn.execute(text("UPDATE jobs SET status = 'succeeded' WHERE job_type = 'transcribe'"))
    loudest = {r[0] for r in q(
        db, "SELECT start_ms FROM highlight_windows WHERE preselected = 1 "
            "ORDER BY 0.6 * audio_signal + 0.4 * chat_signal DESC, start_ms LIMIT 3")}

    class RejectLoudest(FakeJudge):
        def _respond(self, w):
            score = 20 if w.start_ms in loudest else 90
            return super()._respond(w).model_copy(update={"score": score})

    monkeypatch.setattr(sh, "get_judge", lambda engine: RejectLoudest())
    assert run_score(db)[0] == "succeeded"
    result = clips(db)
    assert len(result) == 3  # 25 menit: maks. 3 walau lebih banyak yang lolos
    assert all(c.score_llm == 90 for c in result)


def test_channel_default_preset_used(db, fake):
    with db.begin() as conn:
        conn.execute(text("UPDATE channels SET default_layout_preset_id = "
                          "(SELECT id FROM layout_presets WHERE code = 'gaming')"))
    run_score(db)
    gaming = q(db, "SELECT id FROM layout_presets WHERE code = 'gaming'")[0][0]
    assert {c.layout_preset_id for c in clips(db)} == {gaming}


def test_transcribed_range_limits_windows(db, fake):
    with db.begin() as conn:
        conn.execute(text("INSERT INTO jobs (job_type, source_stream_id, status, checkpoint) "
                          "VALUES ('transcribe', 1, 'succeeded', :c)"),
                     {"c": json.dumps({"range": {"start_ms": 0, "end_ms": 300_000}})})
    run_score(db)
    assert q(db, "SELECT max(end_ms) FROM highlight_windows")[0][0] <= 300_000
    assert all(c.end_ms <= 300_000 for c in clips(db))


def test_missing_video_fails_first_run(db, fake):
    with db.begin() as conn:
        conn.execute(text("UPDATE source_streams SET video_path = NULL"))
    status, error, _ = run_score(db)
    assert (status, error) == ("failed", sh.MSG_NO_SOURCE)


def test_tc026_rescore_replaces_candidates_only(api, db, monkeypatch):
    first = FakeJudge()
    monkeypatch.setattr(sh, "get_judge", lambda engine: first)
    with db.begin() as conn:  # satu kalimat saja akan merapatkan semua Kandidat ke tempat yang sama
        conn.execute(text("DELETE FROM transcript_segments"))
    run_score(db)
    original = clips(db)
    assert original
    with db.begin() as conn:
        conn.execute(text("UPDATE source_streams SET status = 'ready'"))
        conn.execute(text("UPDATE clips SET status = 'approved' WHERE id = :i"),
                     {"i": original[0].id})
        conn.execute(text(
            "INSERT INTO clips (id, source_stream_id, origin, status, start_ms, end_ms, "
            "layout_preset_id, subtitle_style_id, output_video_path, render_manifest) VALUES "
            "(900, 1, 'live_marker', 'candidate', 100000, 130000, 1, 1, NULL, NULL), "
            "(901, 1, 'auto', 'rendered', 1200000, 1230000, 1, 1, 'x.mp4', :rm)"),
            {"rm": '{"manifest_version":1}'})
        conn.execute(text("UPDATE settings SET value = '{\"audio\": 0.6, \"chat\": 0.2, "
                          "\"llm\": 0.2}' WHERE key = 'score_weights'"))
    kept_before = q(db, "SELECT id, status, start_ms, end_ms FROM clips WHERE id IN (:a, 900, 901)",
                    a=original[0].id)

    second = FakeJudge()
    monkeypatch.setattr(sh, "get_judge", lambda engine: second)
    r = api.post("/api/v1/streams/1/rescore")
    assert r.status_code == 202 and r.json()["job"]["job_type"] == "score_highlights"
    assert q(db, "SELECT status FROM source_streams") == [("processing",)]
    run_job(claim(db, heavy=True))

    assert second.calls == []  # jendela `done` tidak dinilai ulang
    assert q(db, "SELECT id, status, start_ms, end_ms FROM clips WHERE id IN (:a, 900, 901)",
             a=original[0].id) == kept_before
    new = [c for c in clips(db) if c.origin == "auto" and c.status == "candidate"]
    assert {c.id for c in new}.isdisjoint({c.id for c in original})
    for c in new:  # tidak menimpa rentang Klip yang dipertahankan (BR-005)
        assert c.start_ms >= original[0].end_ms - 5000 or c.end_ms <= original[0].start_ms + 5000
    # bobot baru dipakai: audio 0,6 → skor teratas naik
    assert new[0].score == round(100 * (0.6 * new[0].score_audio + 0.2 * new[0].score_chat
                                        + 0.2 * new[0].score_llm / 100))


@pytest.mark.parametrize(("method", "path", "body"), [
    ("PATCH", "", {"title": "Judul saya"}),
    ("PUT", "/edit", {"layers": [], "source_volume_pct": 40,
                      "texts": [{"text": "Halo", "duration_ms": 2_000}]}),
    ("PUT", "/regions", {"save_as_channel_default": False, "apply_to_stream_clips": False,
                         "regions": [{"role": "cam", "x": 0.6, "y": 0.1, "w": 0.3, "h": 0.3},
                                     {"role": "content", "x": 0.0, "y": 0.0, "w": 0.5, "h": 1.0}]}),
])
def test_rescore_keeps_edited_candidates(api, db, fake, method, path, body):
    """#105: Kandidat `auto` yang sudah diedit tidak dihapus, ditimpa, atau diberi region cam baru."""
    setup_gaming(db, face_y=0.78)
    with db.begin() as conn:
        conn.execute(text("DELETE FROM transcript_segments"))
    run_score(db)
    edited, *others = [c.id for c in clips(db)]
    assert others
    with db.begin() as conn:
        conn.execute(text("UPDATE source_streams SET status = 'ready'"))
        conn.execute(text("DELETE FROM cam_regions WHERE clip_id = :i"), {"i": edited})
        # waktu tersimpan per detik: mundurkan supaya edit di bawah terlihat sebagai perubahan
        conn.execute(text("UPDATE clips SET title = 'lama', created_at = '2026-01-01T00:00:00Z', "
                          "updated_at = '2026-01-01T00:00:00Z'"))
    assert api.get(f"/api/v1/clips/{others[0]}").status_code == 200  # membuka Klip bukan edit
    r = api.request(method, f"/api/v1/clips/{edited}{path}", json=body)
    assert r.status_code == 200, r.text

    def saved():
        return [q(db, f"SELECT * FROM {table} WHERE {key} = :i", i=edited)
                for table, key in (("clips", "id"), ("cam_regions", "clip_id"), ("clip_texts", "clip_id"))]

    before = saved()

    assert api.post("/api/v1/streams/1/rescore").status_code == 202
    run_job(claim(db, heavy=True))

    assert saved() == before
    after = clips(db)
    assert len(after) > 1 and all(c.title != "lama" for c in after if c.id != edited)
    ranges = sorted((c.start_ms, c.end_ms) for c in after)
    assert all(b[0] >= a[1] - 5_000 for a, b in itertools.pairwise(ranges))


class BrokenJudge(FakeJudge):
    """Penyedia membalas galat untuk jendela di `broken` (None = semua)."""

    def __init__(self, detail="HTTP 503", broken=None):
        super().__init__()
        self.detail, self.broken = detail, broken

    def judge(self, window, *, should_cancel=None):
        if self.broken is None or window.key in self.broken:
            return JudgeResult("failed", detail=self.detail, attempts=1)
        return super().judge(window)


def llm_failures(api, db):
    with db.begin() as conn:
        conn.execute(text("UPDATE source_streams SET status = 'ready'"))
    r = api.get("/api/v1/streams/1")
    assert r.status_code == 200, r.text
    return r.json()["llm_failures"]


def test_llm_failure_is_reported_until_rescored(api, db, monkeypatch):
    """#107: Job tetap sukses, tetapi Pengguna tahu semua penilaian LLM gagal dan sebabnya."""
    monkeypatch.setattr(sh, "get_judge", lambda engine: BrokenJudge())
    assert run_score(db)[0] == "succeeded"
    total = q(db, "SELECT count(*) FROM highlight_windows WHERE preselected = 1")[0][0]
    failures = llm_failures(api, db)
    assert (failures["failed"], failures["total"]) == (total, total)
    assert "HTTP 503" in failures["reason"] and "proxy" in failures["reason"]

    monkeypatch.setattr(sh, "get_judge", lambda engine: FakeJudge())
    assert api.post("/api/v1/streams/1/rescore").status_code == 202
    run_job(claim(db, heavy=True))
    assert llm_failures(api, db) is None


def test_partial_llm_failure_counts_only_failed_windows(api, db, monkeypatch):
    monkeypatch.setattr(sh, "get_judge", lambda engine: BrokenJudge("ReadTimeout", {570_000}))
    run_score(db)
    failures = llm_failures(api, db)
    assert failures["failed"] == 1 < failures["total"]
    assert "tidak menjawab" in failures["reason"]


def test_missing_llm_key_is_reported_with_its_fix(api, db, monkeypatch):
    def unavailable(engine):
        raise JudgeUnavailable("API key LLM belum diisi. Skor memakai Sinyal Audio dan Chat saja.")

    monkeypatch.setattr(sh, "get_judge", unavailable)
    run_score(db)
    failures = llm_failures(api, db)
    assert failures["failed"] == failures["total"] > 0
    assert failures["reason"] == "API key LLM belum diisi."


def test_no_llm_warning_while_processing_or_healthy(api, db, fake):
    assert api.get("/api/v1/streams/1").json()["llm_failures"] is None  # belum dinilai
    run_score(db)
    assert llm_failures(api, db) is None


def test_rescore_requires_ready(api, db):
    r = api.post("/api/v1/streams/1/rescore")
    assert r.status_code == 409 and r.json()["error"]["code"] == "INVALID_STATE"
    assert api.post("/api/v1/streams/99/rescore").status_code == 404


def test_pipeline_ready_after_scoring(db, fake):
    with db.begin() as conn:
        conn.execute(text("INSERT INTO jobs (job_type, source_stream_id, status) "
                          "VALUES ('detect_layout', 1, 'succeeded')"))
    secrets.set_secret("llm_api_key", "x")
    run_score(db)
    assert q(db, "SELECT status FROM source_streams") == [("ready",)]


# --- Keputusan #102: region cam mengikuti facecam yang pindah, ujung Klip mengikuti ucapan ---

def setup_gaming(db, face_y, channel_region=False):
    """Stream ber-saran Gaming, cam stream di kanan atas, wajah sampel di `face_y`."""
    faces = {str(t): [[0.85, face_y, 0.07, 0.16, 0.9]] for t in range(5_000, DURATION, 10_000)}
    with db.begin() as conn:
        conn.execute(text("UPDATE source_streams SET suggested_layout_preset_id = "
                          "(SELECT id FROM layout_presets WHERE code = 'gaming') WHERE id = 1"))
        conn.execute(text("INSERT INTO jobs (job_type, source_stream_id, status, checkpoint) "
                          "VALUES ('detect_layout', 1, 'succeeded', :c)"),
                     {"c": json.dumps({"faces": faces})})
        owner = "channel_id" if channel_region else "source_stream_id"
        conn.execute(text(
            f"INSERT INTO cam_regions ({owner}, role, x, y, w, h) VALUES "
            "(:o, 'cam', 0.7, 0.0, 0.3, 0.35), (:o, 'content', 0.2, 0.0, 0.5, 1.0)"),
            {"o": 4 if channel_region else 1})


def clip_cams(db):
    return q(db, "SELECT clip_id, x, y, w, h FROM cam_regions WHERE clip_id IS NOT NULL "
                 "AND role = 'cam'")


def test_candidates_get_own_cam_when_facecam_moved(db, fake):
    setup_gaming(db, face_y=0.78)
    status, error, log = run_score(db)
    assert (status, error) == ("succeeded", None)
    cams = clip_cams(db)
    assert {c.clip_id for c in cams} == {c.id for c in clips(db)}
    assert all(c.y <= 0.78 and c.y + c.h >= 0.94 for c in cams)
    assert "posisi kamera disesuaikan" in log


@pytest.mark.parametrize(("face_y", "channel"), [(0.1, False), (0.78, True)])
def test_candidates_keep_inherited_cam(db, fake, face_y, channel):
    """Wajah masih di region stream, atau pemilik sudah mengatur region Kanal."""
    setup_gaming(db, face_y, channel_region=channel)
    assert run_score(db)[0] == "succeeded"
    assert clip_cams(db) == []


def test_manual_clip_gets_own_cam(api, db):
    setup_gaming(db, face_y=0.78)
    r = api.post("/api/v1/streams/1/clips", json={"start_ms": 600_000, "end_ms": 630_000})
    assert r.status_code == 201, r.text
    assert [c.clip_id for c in clip_cams(db)] == [r.json()["id"]]


def test_candidate_edges_follow_speech(db, fake):
    with db.begin() as conn:
        conn.execute(text("DELETE FROM transcript_segments"))
        conn.execute(text(
            "INSERT INTO transcript_segments (source_stream_id, chunk_id, start_ms, end_ms, "
            "speaker, text) VALUES (1, 1, 585000, 596000, 'S1', 'a'), "
            "(1, 1, 597000, 603000, 'S1', 'b')"))
    assert run_score(db)[0] == "succeeded"
    top = clips(db)[0]
    assert (top.start_ms, top.end_ms) == (584_700, 603_800)
