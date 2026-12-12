"""FR-019 Hubungkan Akun Unggah: OAuth, pilih target, daftar & putuskan akun (TC-056, TC-057)."""

from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import text

from klipin.config import get_config
from klipin.publishing import oauth, tokens
from klipin.publishing.base import OAuthResult, PublisherError, PublisherSetupError
from klipin.publishing.fake import FakePublisher


@pytest.fixture(autouse=True)
def _fresh_oauth_state():
    oauth.reset()
    yield
    oauth.reset()


@pytest.fixture
def creds(home, monkeypatch):
    for key, val in (("GOOGLE_OAUTH_CLIENT_ID", "gid"), ("GOOGLE_OAUTH_CLIENT_SECRET", "gsec"),
                     ("META_APP_ID", "mid"), ("META_APP_SECRET", "msec")):
        monkeypatch.setenv(key, val)
    get_config.cache_clear()


def _start(api, platform: str) -> str:
    res = api.get(f"/api/v1/oauth/{platform}/start")
    assert res.status_code == 200, res.text
    url = urlparse(res.json()["authorize_url"])
    assert url.path == f"/oauth/callback/{platform}"
    return parse_qs(url.query)["state"][0]


def _callback(api, platform: str, **params):
    return api.get(f"/oauth/callback/{platform}", params=params, follow_redirects=False)


def _accounts(api) -> dict:
    res = api.get("/api/v1/upload-accounts")
    assert res.status_code == 200
    return {p["platform"]: p for p in res.json()["platforms"]}


def _rows(engine) -> list[tuple]:
    with engine.connect() as conn:
        return conn.execute(text("SELECT platform, external_account_id, target_id, display_name, "
                                 "account_status FROM upload_accounts ORDER BY id")).all()


def test_upload_accounts_lists_all_platforms_with_setup_hint(api, creds):
    by_p = _accounts(api)
    assert list(by_p) == ["youtube", "tiktok", "instagram", "facebook"]
    assert by_p["youtube"] == {"platform": "youtube", "configured": True, "account": None,
                               "limits": None, "setup_hint": None}
    assert by_p["tiktok"]["configured"] is False
    assert by_p["tiktok"]["setup_hint"] == "Isi TIKTOK_CLIENT_KEY & TIKTOK_CLIENT_SECRET (lihat panduan)"


def test_start_unconfigured_platform_rejected(api, creds):
    res = api.get("/api/v1/oauth/tiktok/start")
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "PLATFORM_NOT_CONFIGURED"


def test_tc056_callback_with_wrong_state_rejected(api, engine, creds):
    res = _callback(api, "tiktok", code="x", state="palsu")
    assert res.status_code == 400
    assert "Ulangi" in res.text
    assert _rows(engine) == []


def test_youtube_connect_saves_account_and_token(api, engine, creds, memory_keyring):
    state = _start(api, "youtube")
    res = _callback(api, "youtube", code="fake-code", state=state)
    assert res.status_code == 302
    assert res.headers["location"] == "/#/settings?tab=accounts&connected=youtube"
    assert _rows(engine) == [("youtube", "fake-yt-channel", None, "Kanal Palsu", "connected")]
    assert tokens.load_tokens("klipin/youtube/fake-yt-channel") == {"access_token": "tok-youtube"}

    yt = _accounts(api)["youtube"]
    assert yt["account"]["display_name"] == "Kanal Palsu"
    assert yt["account"]["account_status"] == "connected"
    assert yt["limits"]["visibility_options"] == ["private", "unlisted", "public"]
    # state sekali pakai
    assert _callback(api, "youtube", code="fake-code", state=state).status_code == 400


def test_state_bound_to_platform(api, engine, creds):
    state = _start(api, "youtube")
    assert _callback(api, "facebook", code="fake-code", state=state).status_code == 400
    assert _rows(engine) == []


@pytest.mark.parametrize(("platform", "reason"), [
    ("youtube", "no_yt_channel"), ("instagram", "no_ig_professional"), ("facebook", "no_fb_page")])
def test_account_without_anything_to_post_to_is_explained(api, engine, creds, monkeypatch, platform, reason):
    empty = OAuthResult("x", "x", [], {}, targets=[])
    monkeypatch.setattr(FakePublisher, "finish_oauth", lambda self, *a: empty)
    res = _callback(api, platform, code="fake-code", state=_start(api, platform))
    assert res.headers["location"] == f"/#/settings?tab=accounts&error={reason}"
    assert _rows(engine) == []


@pytest.mark.parametrize(("exc", "code"), [
    (PublisherSetupError("x", "no_permission"), "no_permission"),
    (PublisherSetupError("x", "api_disabled"), "api_disabled"), (PublisherError("x"), "failed")])
def test_setup_mistakes_have_their_own_message(api, engine, creds, monkeypatch, exc, code):
    def fail(self, *args):
        raise exc

    monkeypatch.setattr(FakePublisher, "finish_oauth", fail)
    res = _callback(api, "youtube", code="fake-code", state=_start(api, "youtube"))
    assert res.headers["location"] == f"/#/settings?tab=accounts&error={code}"


def test_access_denied_returns_cancelled(api, engine, creds):
    state = _start(api, "youtube")
    res = _callback(api, "youtube", error="access_denied", state=state)
    assert res.status_code == 302
    assert res.headers["location"] == "/#/settings?tab=accounts&error=cancelled"
    assert _rows(engine) == []


def test_tc057_facebook_page_selection(api, engine, creds, memory_keyring):
    state = _start(api, "facebook")
    res = _callback(api, "facebook", code="fake-code", state=state)
    assert res.headers["location"] == "/#/settings?tab=accounts&select_page=1"
    assert _rows(engine) == []

    targets = api.get("/api/v1/oauth/facebook/targets")
    assert targets.json() == {"targets": [{"id": "111", "name": "Halaman Palsu A"},
                                          {"id": "222", "name": "Halaman Palsu B"}]}
    bad = api.post("/api/v1/oauth/facebook/targets", json={"target_id": "999"})
    assert bad.status_code == 400 and bad.json()["error"]["code"] == "VALIDATION_ERROR"

    ok = api.post("/api/v1/oauth/facebook/targets", json={"target_id": "222"})
    assert ok.status_code == 201
    assert ok.json()["target_id"] == "222" and ok.json()["account_status"] == "connected"
    assert _rows(engine) == [("facebook", "fake-meta-user", "222", "Halaman Palsu B", "connected")]
    saved = tokens.load_tokens("klipin/facebook/fake-meta-user")
    assert saved == {"access_token": "tok-facebook", "page_token": "pt-222"}

    gone = api.get("/api/v1/oauth/facebook/targets")
    assert gone.status_code == 409 and gone.json()["error"]["code"] == "INVALID_STATE"


def test_instagram_single_professional_account_saved_directly(api, engine, creds):
    state = _start(api, "instagram")
    res = _callback(api, "instagram", code="fake-code", state=state)
    assert res.headers["location"] == "/#/settings?tab=accounts&connected=instagram"
    assert _rows(engine) == [("instagram", "fake-meta-user", "333", "akun_palsu_ig", "connected")]


def _insert_account(engine, acc_id: int, external_id: str, status: str = "connected") -> None:
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO upload_accounts (id, platform, external_account_id, display_name, "
            "keyring_ref, scopes, account_status) VALUES (:id, 'youtube', :ext, 'Kanal Lama', "
            ":ref, 's', :st)"),
            {"id": acc_id, "ext": external_id, "ref": f"klipin/youtube/{external_id}", "st": status})
    tokens.save_tokens(f"klipin/youtube/{external_id}", {"access_token": "lama"})


def test_connecting_another_account_disconnects_the_old_one(api, engine, creds, memory_keyring):
    _insert_account(engine, 5, "UC-lama")
    state = _start(api, "youtube")
    _callback(api, "youtube", code="fake-code", state=state)
    # Akun lama tanpa riwayat Unggahan dihapus; tokennya ikut hilang.
    assert _rows(engine) == [("youtube", "fake-yt-channel", None, "Kanal Palsu", "connected")]
    assert tokens.load_tokens("klipin/youtube/UC-lama") is None


def test_reconnect_after_needs_reauth(api, engine, creds, memory_keyring):
    _insert_account(engine, 6, "fake-yt-channel", status="needs_reauth")
    assert _accounts(api)["youtube"]["account"]["account_status"] == "needs_reauth"
    state = _start(api, "youtube")
    _callback(api, "youtube", code="fake-code", state=state)
    assert _rows(engine) == [("youtube", "fake-yt-channel", None, "Kanal Palsu", "connected")]
    assert tokens.load_tokens("klipin/youtube/fake-yt-channel") == {"access_token": "tok-youtube"}


def test_disconnect_keeps_account_with_upload_history(api, engine, creds, memory_keyring):
    _insert_account(engine, 7, "UC-riwayat")
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO source_streams (id, source_type, platform, title, status) "
                          "VALUES (1, 'local_file', 'local', 'S', 'ready')"))
        conn.execute(text(
            "INSERT INTO clips (id, source_stream_id, origin, status, start_ms, end_ms, "
            "layout_preset_id, subtitle_style_id, title) VALUES (1, 1, 'manual', 'approved', 0, "
            "30000, 1, 1, 'K')"))
        conn.execute(text(
            "INSERT INTO uploads (clip_id, platform, mode, upload_account_id, status, title, "
            "error_message) VALUES (1, 'youtube', 'auto', 7, 'failed', 'J', 'x')"))
    res = api.delete("/api/v1/upload-accounts/7")
    assert res.status_code == 200 and res.json() == {"disconnected": True}
    assert _rows(engine) == [("youtube", "UC-riwayat", None, "Kanal Lama", "disconnected")]
    assert tokens.load_tokens("klipin/youtube/UC-riwayat") is None
    assert _accounts(api)["youtube"]["account"] is None


def test_disconnect_without_history_deletes_row(api, engine, creds, memory_keyring):
    _insert_account(engine, 8, "UC-x")
    assert api.delete("/api/v1/upload-accounts/8").status_code == 200
    assert _rows(engine) == []
    assert api.delete("/api/v1/upload-accounts/8").status_code == 404
