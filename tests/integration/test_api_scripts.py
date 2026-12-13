"""API naskah faceless: ide, tulis naskah, tinjau, setujui/tolak (keputusan #98)."""

import pytest

from klipin import scripts, secrets
from klipin.providers.llm.base import SceneDraft, ScriptDraft, ScriptWriterError
from klipin.providers.llm.fake import FakeScriptWriter
from tests.conftest import log_text

URL = "/api/v1/scripts"
SCENE = {"narration": "Halo semua.", "visual": "", "check": "", "suggestion": "", "resolved": False,
         "asset_id": None, "animation_id": None}


@pytest.fixture(autouse=True)
def _llm_key(api):
    secrets.set_secret("llm_api_key", "sk-uji-12345678")


def _idea(api, **over) -> dict:
    resp = api.post(URL, json={"topic": "Kenapa langit biru", "notes": "", "language": "id",
                               "target_seconds": 60, **over})
    assert resp.status_code == 201, resp.text
    return resp.json()


def _written(api) -> dict:
    resp = api.post(f"{URL}/{_idea(api)['id']}/write")
    assert resp.status_code == 200, resp.text
    return resp.json()


def _resolve_all(api, script) -> dict:
    scenes = [{**s, "resolved": True} for s in script["scenes"]]
    return api.patch(f"{URL}/{script['id']}", json={"scenes": scenes}).json()


def _use_writer(monkeypatch, writer):
    monkeypatch.setattr(scripts, "get_script_writer", lambda _engine: writer)


def test_idea_saved_listed_edited_and_deleted(api):
    idea = _idea(api, topic="  Kenapa langit biru  ", notes="singkat")
    assert idea["status"] == "idea" and idea["topic"] == "Kenapa langit biru"
    assert idea["scenes"] == [] and idea["writing"] is False and idea["last_error"] is None
    edited = api.patch(f"{URL}/{idea['id']}", json={"topic": "Kenapa laut asin"}).json()
    assert edited["topic"] == "Kenapa laut asin" and edited["notes"] == "singkat"
    assert [s["id"] for s in api.get(URL).json()["items"]] == [idea["id"]]
    assert api.delete(f"{URL}/{idea['id']}").json() == {"deleted": True}
    assert api.get(URL).json()["items"] == []


@pytest.mark.parametrize("bad", [
    {"topic": "   "}, {"topic": "x" * 201}, {"notes": "x" * 1001}, {"language": "fr"},
    {"target_seconds": 14}, {"target_seconds": 181}, {"asing": 1},
])
def test_idea_validation(api, bad):
    body = {"topic": "T", "notes": "", "language": "id", "target_seconds": 60, **bad}
    assert api.post(URL, json=body).status_code == 400


def test_write_turns_idea_into_reviewable_script(api):
    script = _written(api)
    assert script["status"] == "review" and script["title"]
    assert len(script["scenes"]) >= 2 and script["writing"] is False
    assert any(s["check"] and not s["resolved"] for s in script["scenes"])


def test_approve_requires_resolved_checks(api):
    script = _written(api)
    blocked = api.post(f"{URL}/{script['id']}/approve")
    assert blocked.status_code == 409
    assert "cek fakta" in blocked.json()["error"]["message"]
    _resolve_all(api, script)
    assert api.post(f"{URL}/{script['id']}/approve").json()["status"] == "approved"


def test_approved_script_is_locked_until_reopened(api):
    script = _resolve_all(api, _written(api))
    base = f"{URL}/{script['id']}"
    api.post(f"{base}/approve")
    assert api.patch(base, json={"title": "Baru"}).status_code == 409
    assert api.post(f"{base}/write").status_code == 409
    assert api.post(f"{base}/reopen").json()["status"] == "review"
    assert api.patch(base, json={"title": "Baru"}).json()["title"] == "Baru"


@pytest.mark.parametrize("action", ["approve", "reject", "reopen"])
def test_idea_without_script_has_no_decision(api, action):
    assert api.post(f"{URL}/{_idea(api)['id']}/{action}").status_code == 409


def test_rejected_script_can_be_rewritten_with_note(api, monkeypatch):
    script = _written(api)
    base = f"{URL}/{script['id']}"
    assert api.post(f"{base}/reject").json()["status"] == "rejected"
    writer = FakeScriptWriter()
    _use_writer(monkeypatch, writer)
    again = api.post(f"{base}/write", json={"note": "lebih lucu"}).json()
    assert again["status"] == "review"
    sent = writer.calls[0]
    assert sent.revision_note == "lebih lucu" and sent.current.title == script["title"]


def test_scenes_edit_validated(api):
    script = _written(api)
    base = f"{URL}/{script['id']}"
    ok = api.patch(base, json={"title": "Judul", "scenes": [SCENE]}).json()
    assert ok["title"] == "Judul" and ok["scenes"] == [SCENE]
    for bad in ([], [{**SCENE, "narration": " "}], [SCENE] * 41, [{**SCENE, "lain": 1}]):
        assert api.patch(base, json={"scenes": bad}).status_code == 400
    idea = _idea(api)
    assert api.patch(f"{URL}/{idea['id']}", json={"scenes": [SCENE]}).status_code == 409


@pytest.mark.parametrize(("detail", "expected"), [
    ("HTTP 503: combo menunggu konfirmasi", "HTTP 503"),
    ("HTTP 429", "HTTP 429"),
    ("HTTP 401: bad key", "API key"),
    ("ReadTimeout", "tidak menjawab"),
    ("respons tidak valid: x", "tidak bisa dipakai"),
])
def test_llm_failure_explained_and_old_script_kept(api, home, monkeypatch, detail, expected):
    script = _written(api)

    class Failing(FakeScriptWriter):
        def write(self, inp):
            raise ScriptWriterError(detail=detail)

    _use_writer(monkeypatch, Failing())
    resp = api.post(f"{URL}/{script['id']}/write")
    assert resp.status_code == 502 and expected in resp.json()["error"]["message"]
    kept = api.get(URL).json()["items"][0]
    assert kept["scenes"] == script["scenes"] and kept["status"] == "review"
    assert kept["writing"] is False and expected in kept["last_error"]
    assert detail in log_text(home)  # sebab asli hanya di log
    assert "menunggu konfirmasi" not in kept["last_error"]


def test_crash_during_write_releases_lock(api, monkeypatch):
    idea = _idea(api)

    class Crashing(FakeScriptWriter):
        def write(self, inp):
            raise RuntimeError("bug")

    _use_writer(monkeypatch, Crashing())
    assert api.post(f"{URL}/{idea['id']}/write").status_code == 500
    assert api.get(URL).json()["items"][0]["writing"] is False


def test_missing_key_explained(api):
    idea = _idea(api)
    secrets.delete_secret("llm_api_key")
    resp = api.post(f"{URL}/{idea['id']}/write")
    assert resp.status_code == 409 and resp.json()["error"]["code"] == "SECRET_MISSING"
    assert api.get(URL).json()["items"][0]["writing"] is False


def test_everything_locked_while_writing(api, monkeypatch):
    script = _written(api)
    base = f"{URL}/{script['id']}"
    seen = {}

    class Probe(FakeScriptWriter):
        def write(self, inp):
            seen["write"] = api.post(f"{base}/write").status_code
            seen["patch"] = api.patch(base, json={"title": "x"}).status_code
            seen["reject"] = api.post(f"{base}/reject").status_code
            seen["delete"] = api.delete(base).status_code
            seen["writing"] = api.get(URL).json()["items"][0]["writing"]
            return ScriptDraft(title="T", scenes=[SceneDraft("a", "", "", "")])

    _use_writer(monkeypatch, Probe())
    assert api.post(f"{base}/write").status_code == 200
    assert seen == {"write": 409, "patch": 409, "reject": 409, "delete": 409, "writing": True}


def test_stale_write_lock_expires(api, engine):
    idea = _idea(api)
    with engine.begin() as conn:
        conn.exec_driver_sql("UPDATE scripts SET writing_since = '2020-01-01T00:00:00Z'")
    assert api.get(URL).json()["items"][0]["writing"] is False
    assert api.post(f"{URL}/{idea['id']}/write").status_code == 200


def test_unknown_script_is_404(api):
    assert api.patch(f"{URL}/999", json={"title": "x"}).status_code == 404
    assert api.post(f"{URL}/999/write").status_code == 404
    assert api.delete(f"{URL}/999").status_code == 404
