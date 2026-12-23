"""F-11: tes kontrak adapter YouTube (INT-07) dengan respons tiruan (respx, tanpa jaringan)."""

import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import respx

from klipin.publishing import youtube
from klipin.publishing.base import (
    PublisherAuthError,
    PublisherError,
    PublisherSetupError,
    PublisherTransientError,
    PublishHooks,
    PublishRequest,
    TokenStore,
)
from klipin.worker.process import JobCancelled

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "providers"
API = "https://www.googleapis.com/youtube/v3"
TOKEN = "https://oauth2.googleapis.com/token"
INSERT = "https://www.googleapis.com/upload/youtube/v3/videos"
SESSION = f"{INSERT}?uploadType=resumable&upload_id=sesi-fiktif"
REDIRECT = "http://localhost:8765/oauth/callback/youtube"
CHUNK = youtube.CHUNK_BYTES
SCOPES = "https://www.googleapis.com/auth/youtube.upload https://www.googleapis.com/auth/youtube.readonly"


def fixture(name: str) -> dict:
    return json.loads((FIXTURES / f"youtube_{name}.json").read_text(encoding="utf-8"))


def ok(name: str) -> httpx.Response:
    return httpx.Response(200, json=fixture(name))


def error(status: int, reason: str) -> httpx.Response:
    return httpx.Response(status, json={"error": {"code": status, "message": "rahasia",
                                                  "errors": [{"reason": reason}]}})


def incomplete(last_byte: int | None) -> httpx.Response:
    return httpx.Response(308, headers={} if last_byte is None else {"Range": f"bytes=0-{last_byte}"})


class Store:
    def __init__(self) -> None:
        self.data = {"refresh_token": "1//lama"}
        self.saves = 0

    def as_store(self) -> TokenStore:
        return TokenStore(load=lambda: dict(self.data), save=self._save)

    def _save(self, data: dict) -> None:
        self.data = dict(data)
        self.saves += 1


class Hooks:
    def __init__(self) -> None:
        self.state: dict = {}
        self.seen: list[int] = []
        self.cancelled = False

    def as_hooks(self) -> PublishHooks:
        def progress(pct: int, stage: str) -> None:
            if self.cancelled:
                raise JobCancelled
            self.seen.append(pct)
        return PublishHooks(progress=progress, save_state=lambda **kw: self.state.update(kw),
                            should_cancel=lambda: self.cancelled)


@pytest.fixture(autouse=True)
def no_cached_token():
    youtube.reset_cache()


@pytest.fixture
def video(tmp_path):
    def make(size: int = 1000) -> Path:
        path = tmp_path / "klip.mp4"
        path.write_bytes((bytes(i % 251 for i in range(1000)) * (size // 1000 + 1))[:size])
        return path
    return make


def publisher() -> youtube.YouTubePublisher:
    return youtube.YouTubePublisher("id-uji", "rahasia-uji")


def request(path: Path, **over) -> PublishRequest:
    data = {"upload_id": 7, "platform": "youtube", "file_path": str(path), "file_bytes": path.stat().st_size,
            "duration_ms": 30_000, "title": "Jumpscare", "caption": "Kaget!", "hashtags": ["#horor"],
            "description": "Kaget!\n\n#horor", "visibility": "public", "target_id": None,
            "layout_preset": "gaming", **over}
    return PublishRequest(**data)


def mock_api(*puts) -> dict[str, respx.Route]:
    return {
        "token": respx.post(TOKEN).mock(return_value=ok("refresh")),
        "start": respx.post(url__startswith=INSERT).mock(
            return_value=httpx.Response(200, headers={"Location": SESSION})),
        "put": respx.put(SESSION).mock(side_effect=list(puts) or [ok("video")]),
    }


def ranges(route: respx.Route) -> list[str]:
    return [c.request.headers["Content-Range"] for c in route.calls]


def form(route: respx.Route) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(route.calls.last.request.content.decode()).items()}


def publish(path: Path, hooks: Hooks | None = None, **over):
    return publisher().publish(request(path, **over), Store().as_store(), (hooks or Hooks()).as_hooks())


# --- OAuth & token -------------------------------------------------------------

def test_authorize_url():
    url = urlsplit(publisher().authorize_url("st4te", "chal", REDIRECT))
    assert f"{url.scheme}://{url.netloc}{url.path}" == "https://accounts.google.com/o/oauth2/v2/auth"
    assert {k: v[0] for k, v in parse_qs(url.query).items()} == {
        "client_id": "id-uji", "redirect_uri": REDIRECT, "response_type": "code", "scope": SCOPES,
        "state": "st4te", "code_challenge": "chal", "code_challenge_method": "S256",
        "access_type": "offline", "prompt": "consent select_account"}


@respx.mock
def test_finish_oauth_saves_only_refresh_token():
    token = respx.post(TOKEN).mock(return_value=ok("token"))
    channels = respx.get(f"{API}/channels").mock(return_value=ok("channels"))
    result = publisher().finish_oauth("kode", "verifier", REDIRECT)
    assert form(token) == {"client_id": "id-uji", "client_secret": "rahasia-uji", "code": "kode",
                           "code_verifier": "verifier", "grant_type": "authorization_code",
                           "redirect_uri": REDIRECT}
    assert dict(channels.calls.last.request.url.params) == {"part": "snippet", "mine": "true"}
    assert (result.external_account_id, result.display_name) == ("UCfiktif0001", "Kanal Horor")
    # Access token Google bisa melebihi batas entri Windows Credential Manager.
    assert result.tokens == {"refresh_token": "1//contoh-refresh"}
    assert result.targets is None and result.token_expires_at is None


@respx.mock
def test_finish_oauth_keeps_known_refresh_token_expiry():
    """Project berstatus Testing: refresh token hanya berlaku 7 hari."""
    respx.post(TOKEN).mock(return_value=httpx.Response(
        200, json={**fixture("token"), "refresh_token_expires_in": 604799}))
    respx.get(f"{API}/channels").mock(return_value=ok("channels"))
    assert publisher().finish_oauth("kode", "v", REDIRECT).token_expires_at.endswith("Z")


@respx.mock
def test_finish_oauth_rejects_partial_consent():
    respx.post(TOKEN).mock(return_value=httpx.Response(
        200, json={**fixture("token"), "scope": SCOPES.split()[1]}))
    with pytest.raises(PublisherSetupError, match="izin mengunggah") as exc:
        publisher().finish_oauth("kode", "v", REDIRECT)
    assert exc.value.code == "no_permission"


@respx.mock
@pytest.mark.parametrize("response", [ok("channels_empty"), error(401, "youtubeSignupRequired")])
def test_finish_oauth_without_channel_returns_empty_targets(response):
    respx.post(TOKEN).mock(return_value=ok("token"))
    respx.get(f"{API}/channels").mock(return_value=response)
    assert publisher().finish_oauth("kode", "v", REDIRECT).targets == []


@respx.mock
def test_finish_oauth_explains_disabled_api():
    respx.post(TOKEN).mock(return_value=ok("token"))
    respx.get(f"{API}/channels").mock(return_value=error(403, "accessNotConfigured"))
    with pytest.raises(PublisherSetupError, match="belum diaktifkan") as exc:
        publisher().finish_oauth("kode", "v", REDIRECT)
    assert exc.value.code == "api_disabled"


def test_chunk_is_small_enough_for_visible_progress():
    assert youtube.CHUNK_BYTES <= 2 * 1024 * 1024 and youtube.CHUNK_BYTES % (256 * 1024) == 0


@respx.mock
def test_revoke_sends_refresh_token():
    route = respx.post("https://oauth2.googleapis.com/revoke").mock(return_value=httpx.Response(200))
    publisher().revoke(Store().as_store())
    assert form(route) == {"token": "1//lama"}


@respx.mock
def test_access_token_is_cached_in_memory(video):
    routes = mock_api(ok("video"), ok("video"))
    store = Store()
    for _ in range(2):
        publisher().publish(request(video()), store.as_store(), Hooks().as_hooks())
    assert routes["token"].call_count == 1 and store.saves == 0
    assert form(routes["token"]) == {"client_id": "id-uji", "client_secret": "rahasia-uji",
                                     "grant_type": "refresh_token", "refresh_token": "1//lama"}
    assert routes["start"].calls.last.request.headers["Authorization"] == "Bearer ya29.contoh-akses-baru"


@respx.mock
def test_rotated_refresh_token_is_saved(video):
    routes = mock_api()
    routes["token"].mock(return_value=httpx.Response(200, json={**fixture("refresh"),
                                                                "refresh_token": "1//baru"}))
    store = Store()
    publisher().publish(request(video()), store.as_store(), Hooks().as_hooks())
    assert store.data == {"refresh_token": "1//baru"}


@respx.mock
def test_tc112_refresh_uses_the_client_saved_with_the_account(video):
    routes = mock_api(ok("video"))
    routes["token"].mock(return_value=httpx.Response(200, json={**fixture("refresh"),
                                                                "refresh_token": "1//baru"}))
    store = Store()
    own = {"client_id": "928-abc.apps.googleusercontent.com", "client_secret": "GOCSPX-x"}
    store.data.update(own)
    publisher().publish(request(video()), store.as_store(), Hooks().as_hooks())
    sent = form(routes["token"])
    assert {k: sent[k] for k in own} == own
    assert store.data == {"refresh_token": "1//baru", **own}


@respx.mock
def test_wrong_client_secret_is_explained():
    respx.post(TOKEN).mock(return_value=httpx.Response(401, json={
        "error": "invalid_client", "error_description": "The provided client secret is invalid."}))
    with pytest.raises(PublisherSetupError, match="Client ID atau client secret") as exc:
        publisher().finish_oauth("kode", "verifier", REDIRECT)
    assert exc.value.code == "invalid_client"


@respx.mock
def test_tc061_revoked_refresh_token_is_auth_error(video):
    routes = mock_api()
    routes["token"].mock(return_value=httpx.Response(400, json=fixture("token_error")))
    with pytest.raises(PublisherAuthError):
        publish(video())


# --- limits ------------------------------------------------------------------

def test_limits_allow_public_without_audit():
    """Sejak 2 November 2026 project yang belum diaudit tidak lagi dikunci private."""
    lim = publisher().limits(Store().as_store())
    assert lim.visibility_options == ["private", "unlisted", "public"]
    assert lim.draft is False
    assert (lim.max_duration_s, lim.caption_max, lim.title_max) == (180, 5000, 100)


# --- publish -----------------------------------------------------------------

@respx.mock
def test_publish_small_file(video):
    routes = mock_api()
    hooks = Hooks()
    path = video()
    result = publish(path, hooks)
    start = routes["start"].calls.last.request
    assert dict(start.url.params) == {"uploadType": "resumable", "part": "snippet,status"}
    assert start.headers["X-Upload-Content-Length"] == "1000"
    assert start.headers["X-Upload-Content-Type"] == "video/mp4"
    assert json.loads(start.content) == {
        "snippet": {"title": "Jumpscare", "description": "Kaget!\n\n#horor", "categoryId": "20"},
        "status": {"privacyStatus": "public", "selfDeclaredMadeForKids": False}}
    assert ranges(routes["put"]) == ["bytes 0-999/1000"]
    assert routes["put"].calls.last.request.content == path.read_bytes()
    assert (result.external_post_id, result.external_url, result.posted_as_private) == (
        "vidFiktif01", "https://youtu.be/vidFiktif01", False)
    assert hooks.state == {"resumable_session_url": SESSION}


@respx.mock
@pytest.mark.parametrize(("preset", "category"), [("gaming", "20"), ("podcast", "22"), (None, "22")])
def test_category_follows_layout_preset(video, preset, category):
    routes = mock_api()
    publish(video(), layout_preset=preset)
    assert json.loads(routes["start"].calls.last.request.content)["snippet"]["categoryId"] == category


@respx.mock
@pytest.mark.parametrize(("asked", "got", "forced"), [
    ("public", "private", True), ("private", "private", False), (None, "private", False),
    ("unlisted", "unlisted", False)])
def test_posted_as_private_only_when_youtube_forces_it(video, asked, got, forced):
    body = fixture("video")
    body["status"]["privacyStatus"] = got
    routes = mock_api(httpx.Response(201, json=body))
    assert publish(video(), visibility=asked).posted_as_private is forced
    sent = json.loads(routes["start"].calls.last.request.content)["status"]["privacyStatus"]
    assert sent == (asked or "private")


@respx.mock
def test_large_file_follows_range_reported_by_server(video):
    """Server boleh menerima sebagian potongan; potongan berikutnya mulai dari byte yang dilaporkan."""
    total = 2 * CHUNK + 500
    half = CHUNK + CHUNK // 2
    routes = mock_api(incomplete(CHUNK - 1), incomplete(half - 1), ok("video"))
    hooks = Hooks()
    path = video(total)
    publish(path, hooks)
    assert ranges(routes["put"]) == [
        f"bytes 0-{CHUNK - 1}/{total}", f"bytes {CHUNK}-{2 * CHUNK - 1}/{total}",
        f"bytes {half}-{total - 1}/{total}"]
    assert routes["put"].calls.last.request.content == path.read_bytes()[half:]
    assert hooks.seen == sorted(hooks.seen)


@respx.mock
def test_server_that_never_advances_is_transient(video):
    mock_api(incomplete(None))
    with pytest.raises(PublisherTransientError):
        publish(video(CHUNK + 10))


@respx.mock
@pytest.mark.parametrize(("description", "message"), [
    ("a" * 5001, "5000 karakter"), ("aku <3 kamu", "tanda < atau >")])
def test_invalid_description_is_rejected_before_upload(video, description, message):
    routes = mock_api()
    with pytest.raises(PublisherError, match=message):
        publish(video(), description=description)
    assert not routes["start"].called


@respx.mock
@pytest.mark.parametrize(("response", "kind", "message"), [
    (httpx.Response(403, json=fixture("error_quota")), PublisherError, "Kuota unggah harian habis, coba besok"),
    (error(400, "uploadLimitExceeded"), PublisherError, "Batas unggah harian kanal YouTube"),
    (error(403, "accessNotConfigured"), PublisherError, "YouTube Data API v3 belum diaktifkan"),
    (error(401, "youtubeSignupRequired"), PublisherError, "belum punya kanal YouTube"),
    (error(403, "insufficientPermissions"), PublisherAuthError, None),
    (error(403, "rateLimitExceeded"), PublisherTransientError, None),
    (error(503, "backendError"), PublisherTransientError, None),
    (httpx.Response(502, text="<html>"), PublisherTransientError, None),
    (error(400, "kodeBaru"), PublisherError, r"YouTube menolak permintaan \(kodeBaru\)"),
])
def test_error_reasons_map_to_error_class(video, response, kind, message):
    routes = mock_api()
    routes["start"].mock(return_value=response)
    with pytest.raises(PublisherError, match=message) as exc:
        publish(video())
    special = (PublisherAuthError, PublisherTransientError)
    assert isinstance(exc.value, special) is (kind in special) and isinstance(exc.value, kind)
    assert "rahasia" not in str(exc.value)


@respx.mock
def test_rejected_access_token_is_refreshed_once(video):
    routes = mock_api(error(401, "authError"), ok("video"))
    publish(video())
    assert routes["token"].call_count == 2


@respx.mock
def test_access_token_rejected_twice_is_auth_error(video):
    routes = mock_api()
    routes["start"].mock(return_value=error(401, "authError"))
    with pytest.raises(PublisherAuthError):
        publish(video())
    assert routes["start"].call_count == 2


@respx.mock
def test_cancel_between_chunks_creates_no_video(video):
    hooks = Hooks()

    def cancel(_request):
        hooks.cancelled = True
        return incomplete(CHUNK - 1)

    routes = mock_api()
    routes["put"].mock(side_effect=cancel)
    with pytest.raises(JobCancelled):
        publish(video(CHUNK + 10), hooks)
    assert routes["put"].call_count == 1


# --- melanjutkan tanpa memposting dobel ---------------------------------------

@respx.mock
def test_lost_response_of_last_chunk_does_not_post_twice(video):
    routes = mock_api(httpx.ReadTimeout("x"), ok("video"))
    hooks = Hooks()
    path = video()
    with pytest.raises(PublisherTransientError):
        publish(path, hooks)
    result = publish(path, hooks, **hooks.state)
    assert result.external_post_id == "vidFiktif01"
    assert ranges(routes["put"]) == ["bytes 0-999/1000", "bytes */1000"]
    assert routes["put"].calls.last.request.headers["Content-Length"] == "0"
    assert routes["start"].call_count == 1


@respx.mock
def test_interrupted_upload_resumes_from_stored_bytes(video):
    total = CHUNK + 500
    routes = mock_api(incomplete(CHUNK - 1), ok("video"))
    publish(video(total), resumable_session_url=SESSION)
    assert ranges(routes["put"]) == [f"bytes */{total}", f"bytes {CHUNK}-{total - 1}/{total}"]
    assert not routes["start"].called


@respx.mock
def test_expired_session_starts_over(video):
    routes = mock_api(httpx.Response(404), ok("video"))
    hooks = Hooks()
    publish(video(), hooks, resumable_session_url=SESSION)
    assert routes["start"].call_count == 1 and ranges(routes["put"])[-1] == "bytes 0-999/1000"


@respx.mock
def test_session_expiring_mid_upload_is_retried_from_start(video):
    mock_api(httpx.Response(404))
    hooks = Hooks()
    with pytest.raises(PublisherTransientError):
        publish(video(), hooks)
    assert hooks.state == {"resumable_session_url": None}
