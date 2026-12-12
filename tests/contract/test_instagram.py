"""F-12: tes kontrak adapter Instagram (INT-11, TC-060) dengan respons tiruan (respx, tanpa jaringan)."""

import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import respx

from klipin.publishing import instagram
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
GRAPH = "https://graph.facebook.com/v27.0"
UPLOAD_URL = "https://rupload.facebook.com/ig-api-upload/v27.0/900001"
REDIRECT = "http://localhost:8765/oauth/callback/instagram"
STORE = TokenStore(load=lambda: {"access_token": "EAAhalaman", "user_id": "10001"}, save=lambda t: None)


def fixture(name: str) -> dict:
    return json.loads((FIXTURES / f"instagram_{name}.json").read_text(encoding="utf-8"))


def ok(name: str) -> httpx.Response:
    return httpx.Response(200, json=fixture(name))


def error(code: int, subcode: int | None = None, status: int = 400, **extra) -> httpx.Response:
    return httpx.Response(status, json={"error": {"message": "EAAbocor", "code": code,
                                                  "error_subcode": subcode, **extra}})


class Hooks:
    def __init__(self) -> None:
        self.state: dict = {}
        self.cancel_at: int | None = None
        self.seen: list[int] = []

    def as_hooks(self) -> PublishHooks:
        def progress(pct: int, stage: str) -> None:
            if self.cancel_at is not None and pct >= self.cancel_at:
                raise JobCancelled
            self.seen.append(pct)
        return PublishHooks(progress=progress, save_state=lambda **kw: self.state.update(kw),
                            should_cancel=lambda: False)


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(instagram, "sleep", lambda s: None)


@pytest.fixture
def video(tmp_path):
    path = tmp_path / "klip.mp4"
    path.write_bytes(bytes(i % 251 for i in range(1000)))
    return path


def publisher() -> instagram.InstagramPublisher:
    return instagram.InstagramPublisher("app-uji", "rahasia-uji")


def request(path: Path, **over) -> PublishRequest:
    data = {"upload_id": 7, "platform": "instagram", "file_path": str(path),
            "file_bytes": path.stat().st_size, "duration_ms": 30_000, "title": None, "caption": "Kaget!",
            "hashtags": ["#horor"], "description": "Kaget!\n\n#horor", "visibility": None,
            "target_id": "178001", **over}
    return PublishRequest(**data)


def mock_api(status=("status_finished",)) -> dict[str, respx.Route]:
    return {
        "create": respx.post(f"{GRAPH}/178001/media").mock(return_value=ok("container")),
        "upload": respx.post(UPLOAD_URL).mock(return_value=ok("upload_ok")),
        "status": respx.get(f"{GRAPH}/900001").mock(side_effect=[ok(s) for s in status]),
        "publish": respx.post(f"{GRAPH}/178001/media_publish").mock(return_value=ok("publish")),
        "permalink": respx.get(f"{GRAPH}/180001").mock(return_value=ok("permalink")),
    }


def form(route: respx.Route) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(route.calls.last.request.content.decode()).items()}


# --- OAuth -------------------------------------------------------------------

def mock_oauth(accounts: dict | None = None, permissions: dict | None = None) -> respx.Route:
    token = respx.get(f"{GRAPH}/oauth/access_token").mock(side_effect=[ok("token"), ok("token_long")])
    respx.get(f"{GRAPH}/me").mock(return_value=ok("me"))
    respx.get(f"{GRAPH}/me/permissions").mock(
        return_value=httpx.Response(200, json=permissions or fixture("permissions")))
    respx.get(f"{GRAPH}/me/accounts").mock(
        return_value=httpx.Response(200, json=accounts or fixture("accounts")))
    return token


def test_authorize_url():
    url = urlsplit(publisher().authorize_url("st4te", "chal", REDIRECT))
    assert f"{url.scheme}://{url.netloc}{url.path}" == "https://www.facebook.com/v27.0/dialog/oauth"
    assert {k: v[0] for k, v in parse_qs(url.query).items()} == {
        "client_id": "app-uji", "redirect_uri": REDIRECT, "state": "st4te", "response_type": "code",
        "scope": "instagram_basic,instagram_content_publish,pages_show_list,pages_read_engagement",
        "auth_type": "rerequest"}


@respx.mock
def test_finish_oauth_lists_professional_accounts_with_page_token():
    token = mock_oauth()
    result = publisher().finish_oauth("kode", "verifier", REDIRECT)
    first, second = (dict(c.request.url.params) for c in token.calls)
    assert first == {"client_id": "app-uji", "client_secret": "rahasia-uji", "code": "kode",
                     "redirect_uri": REDIRECT}
    assert second == {"grant_type": "fb_exchange_token", "client_id": "app-uji",
                      "client_secret": "rahasia-uji", "fb_exchange_token": "EAAcontohpendek"}
    assert (result.external_account_id, result.display_name) == ("10001", "Pemilik Klip")
    assert "instagram_content_publish" in result.scopes
    # Hanya Halaman yang punya akun Instagram; token Halaman dari token panjang tidak punya kedaluwarsa.
    assert [(t.id, t.name, t.tokens) for t in result.targets] == [
        ("178001", "klip.horor", {"access_token": "EAAcontohhalaman501"})]
    assert result.tokens == {"user_id": "10001"} and result.token_expires_at is None


@respx.mock
def test_finish_oauth_without_instagram_account_returns_empty_targets():
    mock_oauth(accounts={"data": [{"id": "502", "name": "Tanpa IG", "access_token": "x"}]})
    assert publisher().finish_oauth("kode", "v", REDIRECT).targets == []


@respx.mock
def test_finish_oauth_with_declined_publish_permission_is_rejected():
    mock_oauth(permissions={"data": [{"permission": "instagram_content_publish", "status": "declined"}]})
    with pytest.raises(PublisherSetupError, match="izin memposting") as exc:
        publisher().finish_oauth("kode", "v", REDIRECT)
    assert exc.value.code == "no_permission"


@respx.mock
def test_revoke_only_drops_instagram_permissions():
    """Akun Facebook memakai aplikasi dan pengguna Meta yang sama, jadi izin Halaman jangan ikut dicabut."""
    routes = [respx.delete(f"{GRAPH}/10001/permissions/{p}").mock(return_value=httpx.Response(200, json=True))
              for p in ("instagram_content_publish", "instagram_basic")]
    publisher().revoke(STORE)
    assert all(r.call_count == 1 for r in routes)
    assert routes[0].calls.last.request.headers["Authorization"] == "OAuth app-uji|rahasia-uji"


def test_limits_have_no_visibility_choice():
    assert publisher().limits(STORE).as_dict() == {
        "max_duration_s": 900, "max_bytes": 300_000_000, "caption_max": 2200, "title_max": None,
        "visibility_options": [], "forced_private_reason": None}


# --- publish -----------------------------------------------------------------

@respx.mock
def test_tc060_waits_for_container_then_publishes_once(video):
    routes = mock_api(("status_in_progress",) * 3 + ("status_finished",))
    hooks = Hooks()
    result = publisher().publish(request(video), STORE, hooks.as_hooks())
    assert form(routes["create"]) == {"media_type": "REELS", "upload_type": "resumable",
                                      "caption": "Kaget!\n\n#horor"}
    assert routes["create"].calls.last.request.headers["Authorization"] == "OAuth EAAhalaman"
    upload = routes["upload"].calls.last.request
    assert (upload.headers["offset"], upload.headers["file_size"]) == ("0", "1000")
    assert upload.headers["Content-Length"] == "1000" and "Transfer-Encoding" not in upload.headers
    assert upload.headers["Authorization"] == "OAuth EAAhalaman" and upload.content == video.read_bytes()
    assert routes["status"].call_count == 4 and routes["publish"].call_count == 1
    assert form(routes["publish"]) == {"creation_id": "900001"}
    assert (result.external_post_id, result.external_url, result.posted_as_private) == (
        "180001", "https://www.instagram.com/reel/Cfiktif01/", False)
    assert hooks.state == {"platform_publish_id": "900001", "resumable_session_url": UPLOAD_URL}
    assert hooks.seen == sorted(hooks.seen)


@respx.mock
def test_missing_permalink_does_not_fail_a_published_reel(video):
    routes = mock_api()
    routes["permalink"].mock(return_value=httpx.Response(500))
    result = publisher().publish(request(video), STORE, Hooks().as_hooks())
    assert (result.external_post_id, result.external_url) == ("180001", None)


@respx.mock
@pytest.mark.parametrize(("description", "message"), [
    ("a" * 2201, "2200 karakter"),
    (" ".join(f"#t{i}" for i in range(31)), "30 hashtag"),
    (" ".join(f"@u{i}" for i in range(21)), "20 sebutan"),
])
def test_caption_over_limit_is_rejected_before_upload(video, description, message):
    routes = mock_api()
    with pytest.raises(PublisherError, match=message):
        publisher().publish(request(video, description=description), STORE, Hooks().as_hooks())
    assert not routes["create"].called


@respx.mock
@pytest.mark.parametrize(("response", "kind", "message"), [
    (ok("error_token"), PublisherAuthError, None),
    (error(102), PublisherAuthError, None),
    (ok("error_daily_limit"), PublisherError, "Batas posting harian Instagram tercapai"),
    (error(4, 2207051), PublisherError, "membatasi aktivitas"),
    (error(4), PublisherTransientError, None),
    (error(2), PublisherTransientError, None),
    (error(9007, 2207027), PublisherTransientError, None),
    (error(999, is_transient=True), PublisherTransientError, None),
    (httpx.Response(503, text="<html>"), PublisherTransientError, None),
    (error(10), PublisherError, "Page Publishing Authorization"),
    (error(200), PublisherError, "Page Publishing Authorization"),
    (error(100, error_user_msg="Video terlalu pendek."), PublisherError, "Video terlalu pendek."),
    (error(100), PublisherError, r"\(100\)"),
])
def test_graph_errors_map_to_error_class(video, response, kind, message):
    routes = mock_api()
    routes["create"].mock(return_value=response)
    with pytest.raises(PublisherError, match=message) as exc:
        publisher().publish(request(video), STORE, Hooks().as_hooks())
    assert type(exc.value) is kind and "EAAbocor" not in str(exc.value)


@respx.mock
def test_container_error_explains_reason_and_is_not_published(video):
    routes = mock_api(("status_error",))
    hooks = Hooks()
    with pytest.raises(PublisherError, match="Format video ditolak Instagram") as exc:
        publisher().publish(request(video), STORE, hooks.as_hooks())
    assert type(exc.value) is PublisherError and not routes["publish"].called
    assert hooks.state == {"platform_publish_id": None, "resumable_session_url": None}


@respx.mock
def test_rejected_upload_is_permanent_error(video):
    routes = mock_api()
    routes["upload"].mock(return_value=httpx.Response(400, json=fixture("upload_failed")))
    with pytest.raises(PublisherError, match="ProcessingFailedError") as exc:
        publisher().publish(request(video), STORE, Hooks().as_hooks())
    assert type(exc.value) is PublisherError


@respx.mock
def test_status_hiccup_does_not_abort(video):
    routes = mock_api()
    routes["status"].mock(side_effect=[httpx.ConnectError("x"), error(2), ok("status_finished")])
    assert publisher().publish(request(video), STORE, Hooks().as_hooks()).external_post_id == "180001"


@respx.mock
def test_processing_timeout_publishes_nothing(video, monkeypatch):
    routes = mock_api(("status_in_progress",))
    monkeypatch.setattr(instagram, "PUBLISH_TIMEOUT_S", -1)
    with pytest.raises(PublisherError, match="belum selesai memproses"):
        publisher().publish(request(video), STORE, Hooks().as_hooks())
    assert not routes["publish"].called


@respx.mock
@pytest.mark.parametrize("cancel_at", [0, 85])
def test_cancel_before_publish_posts_nothing(video, cancel_at):
    routes = mock_api(("status_in_progress", "status_finished"))
    hooks = Hooks()
    hooks.cancel_at = cancel_at
    with pytest.raises(JobCancelled):
        publisher().publish(request(video), STORE, hooks.as_hooks())
    assert not routes["publish"].called


# --- melanjutkan tanpa memposting dobel ---------------------------------------

@respx.mock
def test_lost_publish_response_does_not_post_twice(video):
    routes = mock_api(("status_finished", "status_published"))
    routes["publish"].mock(side_effect=httpx.ReadTimeout("x"))
    hooks = Hooks()
    with pytest.raises(PublisherTransientError):
        publisher().publish(request(video), STORE, hooks.as_hooks())
    result = publisher().publish(request(video, **hooks.state), STORE, hooks.as_hooks())
    assert (result.external_post_id, result.external_url) == ("900001", None)
    assert routes["publish"].call_count == 1 and routes["create"].call_count == 1


@respx.mock
def test_interrupted_upload_resumes_from_transferred_bytes(video):
    routes = mock_api()
    partial = fixture("status_in_progress")
    partial["video_status"]["uploading_phase"] = {"status": "in_progress", "bytes_transferred": 400}
    routes["status"].mock(side_effect=[httpx.Response(200, json=partial), ok("status_finished")])
    publisher().publish(request(video, platform_publish_id="900001", resumable_session_url=UPLOAD_URL),
                        STORE, Hooks().as_hooks())
    upload = routes["upload"].calls.last.request
    assert upload.headers["offset"] == "400" and upload.content == video.read_bytes()[400:]
    assert upload.headers["Content-Length"] == "600" and not routes["create"].called


@respx.mock
def test_rejected_resume_starts_over(video):
    routes = mock_api()
    partial = fixture("status_in_progress")
    partial["video_status"]["uploading_phase"] = {"status": "in_progress", "bytes_transferred": 400}
    routes["status"].mock(return_value=httpx.Response(200, json=partial))
    routes["upload"].mock(return_value=httpx.Response(400, json=fixture("upload_failed")))
    hooks = Hooks()
    with pytest.raises(PublisherTransientError):
        publisher().publish(request(video, platform_publish_id="900001", resumable_session_url=UPLOAD_URL),
                            STORE, hooks.as_hooks())
    assert hooks.state == {"platform_publish_id": None, "resumable_session_url": None}


@respx.mock
def test_retry_continues_uploaded_container(video):
    routes = mock_api(("status_in_progress", "status_finished"))
    publisher().publish(request(video, platform_publish_id="900001"), STORE, Hooks().as_hooks())
    assert not routes["create"].called and not routes["upload"].called
    assert routes["publish"].call_count == 1


@respx.mock
@pytest.mark.parametrize("first", [ok("status_error"), error(100, 33)])
def test_retry_with_dead_container_creates_new_one(video, first):
    routes = mock_api()
    respx.get(f"{GRAPH}/800000").mock(return_value=first)
    publisher().publish(request(video, platform_publish_id="800000"), STORE, Hooks().as_hooks())
    assert routes["create"].call_count == 1 and routes["publish"].call_count == 1
