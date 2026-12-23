"""FR-019 Hubungkan Akun Unggah: OAuth, pilih target, daftar & putuskan akun (TC-056, TC-057)."""

from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import text

from klipin.config import get_config
from klipin.publishing import oauth, registry, tokens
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
    assert by_p["youtube"] == {"platform": "youtube", "configured": True, "accounts": [], "setup_hint": None}
    assert by_p["tiktok"]["configured"] is False
    assert by_p["tiktok"]["setup_hint"] == (
        "Isi TIKTOK_CLIENT_KEY dan TIKTOK_CLIENT_SECRET di file .env, daftarkan "
        "http://localhost:8765/oauth/callback/tiktok sebagai alamat callback di aplikasi developer kamu, "
        "lalu jalankan ulang Klipin.")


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

    [account] = _accounts(api)["youtube"]["accounts"]
    assert account["display_name"] == "Kanal Palsu"
    assert account["account_status"] == "connected" and account["is_default"] is True
    assert account["limits"]["visibility_options"] == ["private", "unlisted", "public"]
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
    (PublisherSetupError("x", "api_disabled"), "api_disabled"),
    (PublisherSetupError("x", "invalid_client"), "invalid_client"), (PublisherError("x"), "failed")])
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
    assert _rows(engine) == [("facebook", "222", "222", "Halaman Palsu B", "connected")]
    saved = tokens.load_tokens("klipin/facebook/222")
    assert saved == {"access_token": "tok-facebook", "page_token": "pt-222"}

    gone = api.get("/api/v1/oauth/facebook/targets")
    assert gone.status_code == 409 and gone.json()["error"]["code"] == "INVALID_STATE"


def test_instagram_single_professional_account_saved_directly(api, engine, creds):
    state = _start(api, "instagram")
    res = _callback(api, "instagram", code="fake-code", state=state)
    assert res.headers["location"] == "/#/settings?tab=accounts&connected=instagram"
    assert _rows(engine) == [("instagram", "333", "333", "akun_palsu_ig", "connected")]


def _insert_account(engine, acc_id: int, external_id: str, status: str = "connected") -> None:
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO upload_accounts (id, platform, external_account_id, display_name, "
            "keyring_ref, scopes, account_status) VALUES (:id, 'youtube', :ext, 'Kanal Lama', "
            ":ref, 's', :st)"),
            {"id": acc_id, "ext": external_id, "ref": f"klipin/youtube/{external_id}", "st": status})
    tokens.save_tokens(f"klipin/youtube/{external_id}", {"access_token": "lama"})


def _connect_youtube(api, monkeypatch, channel_id: str, name: str) -> None:
    result = OAuthResult(channel_id, name, ["s"], {"refresh_token": f"r-{channel_id}"})
    monkeypatch.setattr(FakePublisher, "finish_oauth", lambda self, *a: result)
    _callback(api, "youtube", code="fake-code", state=_start(api, "youtube"))


def _youtube(api) -> dict[str, dict]:
    return {a["display_name"]: a for a in _accounts(api)["youtube"]["accounts"]}


def test_second_account_joins_without_touching_the_first(api, creds, monkeypatch, memory_keyring):
    _connect_youtube(api, monkeypatch, "UC-a", "Kanal A")
    _connect_youtube(api, monkeypatch, "UC-b", "Kanal B")
    accounts = _youtube(api)
    assert [(a["account_status"], a["is_default"]) for a in accounts.values()] == [
        ("connected", True), ("connected", False)]
    assert tokens.load_tokens("klipin/youtube/UC-a") == {"refresh_token": "r-UC-a"}
    assert tokens.load_tokens("klipin/youtube/UC-b") == {"refresh_token": "r-UC-b"}


def test_default_account_can_be_changed(api, creds, monkeypatch, memory_keyring):
    _connect_youtube(api, monkeypatch, "UC-a", "Kanal A")
    _connect_youtube(api, monkeypatch, "UC-b", "Kanal B")
    res = api.post(f"/api/v1/upload-accounts/{_youtube(api)['Kanal B']['id']}/default")
    assert res.status_code == 200 and res.json()["is_default"] is True
    assert {n: a["is_default"] for n, a in _youtube(api).items()} == {"Kanal A": False, "Kanal B": True}
    assert api.post("/api/v1/upload-accounts/999/default").status_code == 404


def test_disconnected_account_cannot_be_default(api, engine, creds, memory_keyring):
    _insert_account(engine, 5, "UC-putus", status="disconnected")
    res = api.post("/api/v1/upload-accounts/5/default")
    assert res.status_code == 409 and res.json()["error"]["code"] == "INVALID_STATE"


def test_disconnecting_default_promotes_oldest_connected(api, engine, creds, monkeypatch, memory_keyring):
    _connect_youtube(api, monkeypatch, "UC-a", "Kanal A")
    _insert_account(engine, 50, "UC-rusak", status="needs_reauth")
    _connect_youtube(api, monkeypatch, "UC-c", "Kanal C")
    _connect_youtube(api, monkeypatch, "UC-d", "Kanal D")
    api.delete(f"/api/v1/upload-accounts/{_youtube(api)['Kanal A']['id']}")
    assert [n for n, a in _youtube(api).items() if a["is_default"]] == ["Kanal C"]


def test_two_pages_of_one_login_live_side_by_side(api, engine, creds, memory_keyring):
    for page in ("111", "222"):
        _callback(api, "facebook", code="fake-code", state=_start(api, "facebook"))
        assert api.post("/api/v1/oauth/facebook/targets", json={"target_id": page}).status_code == 201
    assert [r[2:] for r in _rows(engine)] == [("111", "Halaman Palsu A", "connected"),
                                              ("222", "Halaman Palsu B", "connected")]
    assert tokens.load_tokens("klipin/facebook/111")["page_token"] == "pt-111"
    assert tokens.load_tokens("klipin/facebook/222")["page_token"] == "pt-222"


@pytest.mark.parametrize(("platform", "toks", "revoked"), [
    # Meta & Google memberi izin per pengguna: mencabutnya ikut mematikan akun lain.
    ("facebook", [{"user_id": "u1"}, {"user_id": "u1"}], [2]),
    ("facebook", [{"user_id": "u1"}, {"user_id": "u2"}], [1, 2]),
    ("youtube", [{"refresh_token": "a"}, {"refresh_token": "b"}], [2]),
    # Izin Google berlaku per project, dan awalan client ID adalah nomor project.
    ("youtube", [{"client_id": "1-a"}, {"client_id": "2-b"}], [1, 2]),
    ("youtube", [{"client_id": "1-a"}, {"client_id": "1-b"}], [2]),
    ("youtube", [{}, {"client_id": "gid-b"}], [2]),
    ("tiktok", [{"open_id": "a"}, {"open_id": "b"}], [1, 2]),
])
def test_platform_grant_kept_while_another_account_needs_it(
        api, engine, creds, monkeypatch, memory_keyring, platform, toks, revoked):
    calls = []
    monkeypatch.setattr(FakePublisher, "revoke", lambda self, store: calls.append(store.load()["n"]))
    for n, token in enumerate(toks, 1):
        with engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO upload_accounts (id, platform, external_account_id, target_id, display_name, "
                "keyring_ref, scopes) VALUES (:n, :p, :ext, :ext, 'A', :ref, 's')"),
                {"n": n, "p": platform, "ext": f"e{n}", "ref": f"klipin/{platform}/e{n}"})
        tokens.save_tokens(f"klipin/{platform}/e{n}", {**token, "n": n})
    for n in (1, 2):
        assert api.delete(f"/api/v1/upload-accounts/{n}").status_code == 200
    assert calls == revoked
    assert _rows(engine) == []


def test_reconnect_after_needs_reauth(api, engine, creds, memory_keyring):
    _insert_account(engine, 6, "fake-yt-channel", status="needs_reauth")
    assert _accounts(api)["youtube"]["accounts"][0]["account_status"] == "needs_reauth"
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
    assert _accounts(api)["youtube"]["accounts"] == []


def test_disconnect_without_history_deletes_row(api, engine, creds, memory_keyring):
    _insert_account(engine, 8, "UC-x")
    assert api.delete("/api/v1/upload-accounts/8").status_code == 200
    assert _rows(engine) == []
    assert api.delete("/api/v1/upload-accounts/8").status_code == 404


CLIENT = {"client_id": "928-abc.apps.googleusercontent.com", "client_secret": "GOCSPX-rahasia"}


def _spy_client(monkeypatch) -> list[tuple[str | None, str | None]]:
    """Client Google yang dipakai tiap kali adapter YouTube dibuat."""
    used, real = [], registry.get_publisher

    def spy(platform, cfg=None):
        secret = cfg.google_oauth_client_secret
        used.append((cfg.google_oauth_client_id, secret.get_secret_value() if secret else None))
        return real(platform, cfg)

    monkeypatch.setattr(registry, "get_publisher", spy)
    return used


def _state(res) -> str:
    assert res.status_code == 200, res.text
    return parse_qs(urlparse(res.json()["authorize_url"]).query)["state"][0]


def test_tc112_account_keeps_its_own_google_client(api, engine, creds, monkeypatch, memory_keyring):
    own = (CLIENT["client_id"], CLIENT["client_secret"])
    used = _spy_client(monkeypatch)
    state = _state(api.post("/api/v1/oauth/youtube/start", json=CLIENT))
    res = _callback(api, "youtube", code="fake-code", state=state)
    assert res.headers["location"] == "/#/settings?tab=accounts&connected=youtube"
    assert set(used) == {own}
    assert tokens.load_tokens("klipin/youtube/fake-yt-channel") == {"access_token": "tok-youtube", **CLIENT}

    listing = api.get("/api/v1/upload-accounts")
    assert CLIENT["client_secret"] not in listing.text
    account_id = listing.json()["platforms"][0]["accounts"][0]["id"]

    # hubungkan ulang memakai client yang sama dan tidak menghilangkannya
    used.clear()
    state = _state(api.get("/api/v1/oauth/youtube/start", params={"account_id": account_id}))
    _callback(api, "youtube", code="fake-code", state=state)
    assert set(used) == {own}
    assert tokens.load_tokens("klipin/youtube/fake-yt-channel") == {"access_token": "tok-youtube", **CLIENT}


def test_reconnecting_account_without_own_client_uses_env(api, engine, creds, monkeypatch, memory_keyring):
    _insert_account(engine, 6, "fake-yt-channel", status="needs_reauth")
    used = _spy_client(monkeypatch)
    _state(api.get("/api/v1/oauth/youtube/start", params={"account_id": 6}))
    assert set(used) == {("gid", "gsec")}


def test_reconnect_needs_an_account_of_that_platform(api, engine, creds, memory_keyring):
    _insert_account(engine, 6, "UC-a")
    assert api.get("/api/v1/oauth/youtube/start", params={"account_id": 99}).status_code == 404
    assert api.get("/api/v1/oauth/facebook/start", params={"account_id": 6}).status_code == 404


@pytest.mark.parametrize(("body", "field"), [
    ({**CLIENT, "client_id": "klipin-517514"}, "client_id"),
    ({**CLIENT, "client_id": ""}, "client_id"),
    ({**CLIENT, "client_secret": "  "}, "client_secret"),
    ({**CLIENT, "client_secret": "x" * 200}, "client_secret"),
    ({"client_id": CLIENT["client_id"]}, "client_secret"),
])
def test_google_client_is_validated(api, creds, body, field):
    res = api.post("/api/v1/oauth/youtube/start", json=body)
    assert res.status_code == 400
    assert list(res.json()["error"]["fields"]) == [field]


def test_google_client_is_trimmed(api, creds, memory_keyring):
    padded = {k: f" {v}\n" for k, v in CLIENT.items()}
    state = _state(api.post("/api/v1/oauth/youtube/start", json=padded))
    _callback(api, "youtube", code="fake-code", state=state)
    saved = tokens.load_tokens("klipin/youtube/fake-yt-channel")
    assert {k: saved[k] for k in CLIENT} == CLIENT


def test_own_google_client_is_only_for_youtube(api, creds):
    assert api.post("/api/v1/oauth/tiktok/start", json=CLIENT).status_code in (404, 405)
