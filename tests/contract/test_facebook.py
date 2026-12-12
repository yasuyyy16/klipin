"""F-12: tes kontrak adapter Facebook Reels Halaman (INT-12) dengan respons tiruan (respx, tanpa jaringan)."""

import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import respx

from klipin.publishing import facebook
from klipin.publishing.base import (
    PublisherAuthError,
    PublisherError,
    PublisherTransientError,
    PublishHooks,
    PublishRequest,
    TokenStore,
)
from klipin.worker.process import JobCancelled

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "providers"
GRAPH = "https://graph.facebook.com/v27.0"
UPLOAD_URL = "https://rupload.facebook.com/video-upload/v27.0/700001"
REDIRECT = "http://localhost:8765/oauth/callback/facebook"
STORE = TokenStore(load=lambda: {"access_token": "EAAhalaman", "user_id": "10001"}, save=lambda t: None)
CLEARED = {"platform_publish_id": None, "resumable_session_url": None}


def fixture(name: str, provider: str = "facebook") -> dict:
    return json.loads((FIXTURES / f"{provider}_{name}.json").read_text(encoding="utf-8"))


def ok(name: str, provider: str = "facebook") -> httpx.Response:
    return httpx.Response(200, json=fixture(name, provider))


def error(code: int, subcode: int | None = None) -> httpx.Response:
    return httpx.Response(400, json={"error": {"message": "x", "code": code, "error_subcode": subcode}})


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
def fast(monkeypatch):
    monkeypatch.setattr(facebook, "sleep", lambda s: None)


@pytest.fixture
def video(tmp_path):
    path = tmp_path / "klip.mp4"
    path.write_bytes(bytes(i % 251 for i in range(1000)))
    return path


def publisher() -> facebook.FacebookPublisher:
    return facebook.FacebookPublisher("app-uji", "rahasia-uji")


def request(path: Path, **over) -> PublishRequest:
    data = {"upload_id": 7, "platform": "facebook", "file_path": str(path),
            "file_bytes": path.stat().st_size, "duration_ms": 30_000, "title": None, "caption": "Kaget!",
            "hashtags": ["#horor"], "description": "Kaget!\n\n#horor", "visibility": None,
            "target_id": "501", **over}
    return PublishRequest(**data)


class Api:
    def __init__(self, *status: str) -> None:
        self.reels = respx.post(f"{GRAPH}/501/video_reels").mock(side_effect=self._reels)
        self.upload = respx.post(UPLOAD_URL).mock(return_value=ok("success"))
        self.status = respx.get(f"{GRAPH}/700001").mock(side_effect=[ok(s) for s in status])
        self.starts = 0
        self.finishes: list[dict] = []
        self.finish_response: httpx.Response | Exception = ok("success")

    def _reels(self, req: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(req.content.decode()).items()}
        assert req.headers["Authorization"] == "OAuth EAAhalaman"
        if form["upload_phase"] == "start":
            self.starts += 1
            return ok("start")
        self.finishes.append(form)
        if isinstance(self.finish_response, Exception):
            raise self.finish_response
        return self.finish_response


# --- OAuth -------------------------------------------------------------------

def test_authorize_url_scopes():
    query = parse_qs(urlsplit(publisher().authorize_url("st4te", "chal", REDIRECT)).query)
    assert query["scope"] == ["pages_show_list,pages_read_engagement,pages_manage_posts"]
    assert query["redirect_uri"] == [REDIRECT] and query["state"] == ["st4te"]


@respx.mock
def test_finish_oauth_lists_only_pages_that_can_be_posted_to():
    respx.get(f"{GRAPH}/oauth/access_token").mock(
        side_effect=[ok("token", "instagram"), ok("token_long", "instagram")])
    respx.get(f"{GRAPH}/me").mock(return_value=ok("me", "instagram"))
    respx.get(f"{GRAPH}/me/permissions").mock(return_value=ok("permissions"))
    respx.get(f"{GRAPH}/me/accounts").mock(return_value=ok("accounts"))
    result = publisher().finish_oauth("kode", "v", REDIRECT)
    assert [(t.id, t.name, t.tokens) for t in result.targets] == [
        ("501", "Halaman Horor", {"access_token": "EAAcontohhalaman501"}),
        ("503", "Halaman Gaming", {"access_token": "EAAcontohhalaman503"})]
    assert result.tokens == {"user_id": "10001"} and result.external_account_id == "10001"


@respx.mock
def test_revoke_keeps_permissions_shared_with_instagram():
    route = respx.delete(f"{GRAPH}/10001/permissions/pages_manage_posts").mock(
        return_value=httpx.Response(200, json={"success": True}))
    publisher().revoke(STORE)
    assert route.call_count == 1


def test_limits():
    lim = publisher().limits(STORE)
    assert lim.max_duration_s == 90 and lim.visibility_options == [] and lim.forced_private_reason is None


# --- publish -----------------------------------------------------------------

@respx.mock
def test_publish_reel_to_page(video):
    api = Api("status_publishing", "status_publishing", "status_published")
    hooks = Hooks()
    result = publisher().publish(request(video), STORE, hooks.as_hooks())
    upload = api.upload.calls.last.request
    assert (upload.headers["offset"], upload.headers["file_size"]) == ("0", "1000")
    assert upload.headers["Authorization"] == "OAuth EAAhalaman" and upload.content == video.read_bytes()
    assert api.finishes == [{"upload_phase": "finish", "video_id": "700001", "video_state": "PUBLISHED",
                             "description": "Kaget!\n\n#horor"}]
    assert (result.external_post_id, result.external_url, result.posted_as_private) == (
        "700001", "https://www.facebook.com/reel/700001", False)
    assert hooks.state == {"platform_publish_id": "700001", "resumable_session_url": UPLOAD_URL}
    assert hooks.seen == sorted(hooks.seen)


@respx.mock
@pytest.mark.parametrize(("response", "kind", "message"), [
    (error(190), PublisherAuthError, None),
    (error(1363128), PublisherError, "3 sampai 90 detik"),
    (error(100, 1363127), PublisherError, "Resolusi video ditolak Facebook"),
    (error(200), PublisherError, "Meta menolak izin posting"),
    (error(613), PublisherTransientError, None),
])
def test_finish_errors_map_to_error_class(video, response, kind, message):
    api = Api()
    api.finish_response = response
    with pytest.raises(PublisherError, match=message) as exc:
        publisher().publish(request(video), STORE, Hooks().as_hooks())
    assert type(exc.value) is kind


@respx.mock
def test_processing_error_shows_platform_reason(video):
    Api("status_error")
    hooks = Hooks()
    with pytest.raises(PublisherError, match="minimum resolution of 540p") as exc:
        publisher().publish(request(video), STORE, hooks.as_hooks())
    assert type(exc.value) is PublisherError and hooks.state == CLEARED


@respx.mock
def test_status_hiccup_does_not_abort(video):
    api = Api()
    api.status.mock(side_effect=[httpx.ConnectError("x"), error(2), ok("status_published")])
    assert publisher().publish(request(video), STORE, Hooks().as_hooks()).external_post_id == "700001"


@respx.mock
def test_cancel_before_finish_publishes_nothing(video):
    api = Api()
    hooks = Hooks()

    def uploaded(_request):
        hooks.cancelled = True
        return ok("success")

    api.upload.mock(side_effect=uploaded)
    with pytest.raises(JobCancelled):
        publisher().publish(request(video), STORE, hooks.as_hooks())
    assert api.finishes == []


@respx.mock
@pytest.mark.parametrize("cause", ["cancel", "timeout"])
def test_stopping_after_finish_warns_about_possible_post(video, monkeypatch, cause):
    api = Api()
    hooks = Hooks()

    def publishing(_request):
        hooks.cancelled = cause == "cancel"
        return ok("status_publishing")

    api.status.mock(side_effect=publishing)
    if cause == "timeout":
        monkeypatch.setattr(facebook, "PUBLISH_TIMEOUT_S", -1)
    with pytest.raises(PublisherError, match="tetap bisa terbit") as exc:
        publisher().publish(request(video), STORE, hooks.as_hooks())
    assert type(exc.value) is PublisherError and hooks.state["platform_publish_id"] == "700001"


# --- melanjutkan tanpa memposting dobel ---------------------------------------

@respx.mock
@pytest.mark.parametrize("after", [["status_published"] * 2, ["status_publishing", "status_published"]])
def test_lost_finish_response_does_not_post_twice(video, after):
    api = Api(*after)
    api.finish_response = httpx.ReadTimeout("x")
    hooks = Hooks()
    with pytest.raises(PublisherTransientError):
        publisher().publish(request(video), STORE, hooks.as_hooks())
    result = publisher().publish(request(video, **hooks.state), STORE, hooks.as_hooks())
    assert result.external_post_id == "700001"
    assert api.starts == 1 and len(api.finishes) == 1 and api.upload.call_count == 1


@respx.mock
def test_uploaded_session_is_only_finished(video):
    api = Api("status_uploaded", "status_published")
    publisher().publish(request(video, platform_publish_id="700001"), STORE, Hooks().as_hooks())
    assert api.starts == 0 and not api.upload.called and len(api.finishes) == 1


@respx.mock
def test_interrupted_upload_resumes_from_transferred_bytes(video):
    api = Api("status_uploading", "status_published")
    publisher().publish(request(video, platform_publish_id="700001", resumable_session_url=UPLOAD_URL),
                        STORE, Hooks().as_hooks())
    upload = api.upload.calls.last.request
    assert upload.headers["offset"] == "400" and upload.content == video.read_bytes()[400:]
    assert api.starts == 0 and len(api.finishes) == 1


@respx.mock
@pytest.mark.parametrize("first", [ok("status_error"), ok("status_expired"), ok("status_uploading"),
                                   error(100, 33)])
def test_retry_with_dead_session_starts_new_one(video, first):
    api = Api("status_published")
    respx.get(f"{GRAPH}/600000").mock(return_value=first)
    publisher().publish(request(video, platform_publish_id="600000"), STORE, Hooks().as_hooks())
    assert api.starts == 1 and len(api.finishes) == 1
