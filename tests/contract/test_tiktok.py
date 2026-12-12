"""F-12: tes kontrak adapter TikTok (INT-10, TC-059) dengan respons tiruan (respx, tanpa jaringan)."""

import hashlib
import json
from base64 import urlsafe_b64encode
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import respx

from klipin.publishing import tiktok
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
API = "https://open.tiktokapis.com/v2"
UPLOAD = "https://open-upload.tiktokapis.com/video/"
REDIRECT = "http://localhost:8765/oauth/callback/tiktok"
PUBLISH_ID = "v_pub_file~v2-1.fiktif"
UPLOAD_URL = f"{UPLOAD}?upload_id=fiktif&upload_token=rahasia-unggah"
MB = 1_000_000


def fixture(name: str) -> dict:
    return json.loads((FIXTURES / f"tiktok_{name}.json").read_text(encoding="utf-8"))


def ok(name: str) -> httpx.Response:
    return httpx.Response(200, json=fixture(name))


class Store:
    """Keyring tiruan: `data` adalah isi terakhir yang tersimpan."""

    def __init__(self, expires_at: float | None = None) -> None:
        self.data = {"access_token": "act.lama", "refresh_token": "rft.lama", "open_id": "oid-fiktif-1",
                     "expires_at": tiktok.time() + 3600 if expires_at is None else expires_at}

    def as_store(self) -> TokenStore:
        return TokenStore(load=lambda: dict(self.data), save=self._save)

    def _save(self, data: dict) -> None:
        self.data = dict(data)


class Hooks:
    def __init__(self) -> None:
        self.state: dict = {}
        self.progress: list[tuple[int, str]] = []
        self.cancelled = False

    def as_hooks(self) -> PublishHooks:
        def progress(pct: int, stage: str) -> None:
            if self.cancelled:
                raise JobCancelled
            self.progress.append((pct, stage))
        return PublishHooks(progress=progress, save_state=lambda **kw: self.state.update(kw),
                            should_cancel=lambda: self.cancelled)


@pytest.fixture(autouse=True)
def fast(monkeypatch):
    monkeypatch.setattr(tiktok, "sleep", lambda s: None)
    tiktok.reset_cache()


@pytest.fixture
def video(tmp_path):
    def make(size: int) -> Path:
        path = tmp_path / "klip.mp4"
        path.write_bytes(bytes(i % 251 for i in range(1000)) * (size // 1000) + b"x" * (size % 1000))
        return path
    return make


def publisher(audited: bool = True) -> tiktok.TikTokPublisher:
    return tiktok.TikTokPublisher("ck-uji", "cs-uji", audited=audited)


def request(path: Path, **over) -> PublishRequest:
    data = {"upload_id": 7, "platform": "tiktok", "file_path": str(path), "file_bytes": path.stat().st_size,
            "duration_ms": 30_000, "title": None, "caption": "Kaget!", "hashtags": ["#horor"],
            "description": "Kaget!\n\n#horor", "visibility": "private", "target_id": None, **over}
    return PublishRequest(**data)


def mock_api(*, creator="creator_private", status=("status_complete_private",)) -> dict[str, respx.Route]:
    return {
        "creator": respx.post(f"{API}/post/publish/creator_info/query/").mock(return_value=ok(creator)),
        "init": respx.post(f"{API}/post/publish/video/init/").mock(return_value=ok("init")),
        "draft": respx.post(f"{API}/post/publish/inbox/video/init/").mock(return_value=ok("init")),
        "put": respx.put(url__startswith=UPLOAD).mock(return_value=httpx.Response(201)),
        "status": respx.post(f"{API}/post/publish/status/fetch/").mock(side_effect=[ok(s) for s in status]),
    }


# --- OAuth -------------------------------------------------------------------

@pytest.mark.parametrize(("audited", "scope"), [(True, "video.publish"), (False, "video.upload")])
def test_authorize_url_uses_hex_pkce_challenge(audited, scope):
    digest = hashlib.sha256(b"verifier").digest()
    challenge = urlsafe_b64encode(digest).rstrip(b"=").decode()
    url = urlsplit(publisher(audited).authorize_url("st4te", challenge, REDIRECT))
    assert f"{url.scheme}://{url.netloc}{url.path}" == "https://www.tiktok.com/v2/auth/authorize/"
    assert {k: v[0] for k, v in parse_qs(url.query).items()} == {
        "client_key": "ck-uji", "response_type": "code", "scope": f"user.info.basic,{scope}",
        "redirect_uri": REDIRECT, "state": "st4te", "code_challenge": digest.hex(),
        "code_challenge_method": "S256"}


@respx.mock
def test_finish_oauth_exchanges_code_and_reads_name():
    token = respx.post(f"{API}/oauth/token/").mock(return_value=ok("token"))
    user = respx.get(f"{API}/user/info/").mock(return_value=ok("user_info"))
    result = publisher().finish_oauth("kode", "verifier", REDIRECT)
    sent = {k: v[0] for k, v in parse_qs(token.calls.last.request.content.decode()).items()}
    assert sent == {"client_key": "ck-uji", "client_secret": "cs-uji", "code": "kode",
                    "grant_type": "authorization_code", "redirect_uri": REDIRECT,
                    "code_verifier": "verifier"}
    assert user.calls.last.request.headers["Authorization"] == "Bearer act.contoh-akses-baru-000001"
    assert (result.external_account_id, result.display_name) == ("oid-fiktif-1", "Klip Horor")
    assert result.scopes == ["user.info.basic", "video.publish"] and result.targets is None
    assert result.tokens["refresh_token"] == "rft.contoh-refresh-baru-000001"
    assert result.tokens["expires_at"] > tiktok.time() + 7000
    assert result.token_expires_at.endswith("Z")


@respx.mock
@pytest.mark.parametrize(("audited", "granted"), [
    (True, "user.info.basic"), (False, "user.info.basic,video.publish")])
def test_finish_oauth_without_needed_scope_is_rejected(audited, granted):
    respx.post(f"{API}/oauth/token/").mock(
        return_value=httpx.Response(200, json={**fixture("token"), "scope": granted}))
    with pytest.raises(PublisherSetupError, match="izin mengirim video") as exc:
        publisher(audited).finish_oauth("kode", "verifier", REDIRECT)
    assert exc.value.code == "no_permission"


# --- Token -------------------------------------------------------------------

@respx.mock
def test_expired_access_token_is_refreshed_and_rotated_token_saved():
    token = respx.post(f"{API}/oauth/token/").mock(return_value=ok("token"))
    creator = mock_api()["creator"]
    store = Store(expires_at=0)
    publisher().limits(store.as_store())
    sent = {k: v[0] for k, v in parse_qs(token.calls.last.request.content.decode()).items()}
    assert sent == {"client_key": "ck-uji", "client_secret": "cs-uji", "grant_type": "refresh_token",
                    "refresh_token": "rft.lama"}
    assert store.data["refresh_token"] == "rft.contoh-refresh-baru-000001"
    assert creator.calls.last.request.headers["Authorization"] == "Bearer act.contoh-akses-baru-000001"


@respx.mock
def test_refresh_race_uses_token_saved_by_other_process():
    """API dan Worker me-refresh bersamaan: yang kalah memakai token baru dari keyring."""
    store = Store(expires_at=0)

    def lose(_request):
        store.data = {**store.data, "access_token": "act.pemenang", "refresh_token": "rft.pemenang",
                      "expires_at": tiktok.time() + 7200}
        return httpx.Response(400, json=fixture("token_error"))

    respx.post(f"{API}/oauth/token/").mock(side_effect=lose)
    creator = mock_api()["creator"]
    publisher().limits(store.as_store())
    assert creator.calls.last.request.headers["Authorization"] == "Bearer act.pemenang"


@respx.mock
def test_tc061_rejected_refresh_token_is_auth_error(video):
    respx.post(f"{API}/oauth/token/").mock(return_value=httpx.Response(400, json=fixture("token_error")))
    with pytest.raises(PublisherAuthError):
        publisher().publish(request(video(1000)), Store(expires_at=0).as_store(), Hooks().as_hooks())


@respx.mock
def test_tc061_token_rejected_again_after_refresh_is_auth_error(video):
    token = respx.post(f"{API}/oauth/token/").mock(return_value=ok("token"))
    respx.post(f"{API}/post/publish/creator_info/query/").mock(
        return_value=httpx.Response(401, json=fixture("token_invalid")))
    with pytest.raises(PublisherAuthError):
        publisher().publish(request(video(1000)), Store().as_store(), Hooks().as_hooks())
    assert token.call_count == 1


@respx.mock
def test_revoke_sends_access_token():
    route = respx.post(f"{API}/oauth/revoke/").mock(return_value=httpx.Response(200))
    publisher().revoke(Store().as_store())
    sent = {k: v[0] for k, v in parse_qs(route.calls.last.request.content.decode()).items()}
    assert sent == {"client_key": "ck-uji", "client_secret": "cs-uji", "token": "act.lama"}


# --- limits ------------------------------------------------------------------

@respx.mock
def test_limits_cache_creator_info():
    creator = mock_api(creator="creator_public")["creator"]
    store = Store().as_store()
    for _ in range(2):
        lim = publisher().limits(store)
    assert creator.call_count == 1
    assert lim.max_duration_s == 300 and lim.max_bytes == 4 * 10**9 and lim.caption_max == 2200


@respx.mock
def test_limits_unaudited_is_draft_without_network():
    """Visibilitas draf dipilih di aplikasi TikTok; info kreator butuh izin video.publish."""
    creator = mock_api()["creator"]
    lim = publisher(audited=False).limits(Store().as_store())
    assert lim.draft is True and lim.visibility_options == [] and lim.max_duration_s == 600
    assert not creator.called


@respx.mock
@pytest.mark.parametrize(("creator", "options"), [
    ("creator_public", ["public", "private"]), ("creator_private", ["followers", "private"])])
def test_limits_audited_follow_creator_options(creator, options):
    mock_api(creator=creator)
    lim = publisher(audited=True).limits(Store().as_store())
    assert lim.visibility_options == options and lim.draft is False


# --- publish -----------------------------------------------------------------

@respx.mock
def test_publish_small_file_private(video):
    routes = mock_api(status=("status_processing", "status_complete_private"))
    hooks = Hooks()
    path = video(3 * MB)
    result = publisher().publish(request(path), Store().as_store(), hooks.as_hooks())
    body = json.loads(routes["init"].calls.last.request.content)
    assert body == {
        "post_info": {"title": "Kaget!\n\n#horor", "privacy_level": "SELF_ONLY", "disable_comment": False,
                      "disable_duet": True, "disable_stitch": True, "brand_content_toggle": False,
                      "brand_organic_toggle": False},
        "source_info": {"source": "FILE_UPLOAD", "video_size": 3 * MB, "chunk_size": 3 * MB,
                        "total_chunk_count": 1}}
    put = routes["put"].calls.last.request
    assert str(put.url) == UPLOAD_URL and "Authorization" not in put.headers
    assert put.headers["Content-Range"] == f"bytes 0-{3 * MB - 1}/{3 * MB}"
    assert put.headers["Content-Type"] == "video/mp4" and put.content == path.read_bytes()
    # Postingan private tidak punya ID publik: publish_id dipakai sebagai external_post_id.
    assert (result.external_post_id, result.external_url, result.draft) == (PUBLISH_ID, None, False)
    assert hooks.state == {"platform_publish_id": PUBLISH_ID, "resumable_session_url": UPLOAD_URL}


@respx.mock
def test_publish_large_file_in_sequential_chunks(video):
    routes = mock_api()
    routes["put"].mock(side_effect=[httpx.Response(206), httpx.Response(201)])
    path = video(25 * MB + 123)
    publisher().publish(request(path), Store().as_store(), Hooks().as_hooks())
    info = json.loads(routes["init"].calls.last.request.content)["source_info"]
    assert (info["chunk_size"], info["total_chunk_count"]) == (10 * MB, 2)
    total = 25 * MB + 123
    assert [c.request.headers["Content-Range"] for c in routes["put"].calls] == [
        f"bytes 0-{10 * MB - 1}/{total}", f"bytes {10 * MB}-{total - 1}/{total}"]
    assert b"".join(c.request.content for c in routes["put"].calls) == path.read_bytes()


@respx.mock
def test_publish_public_builds_post_url(video):
    routes = mock_api(creator="creator_public", status=("status_complete_public",))
    result = publisher(audited=True).publish(request(video(1000), visibility="public"),
                                             Store().as_store(), Hooks().as_hooks())
    assert json.loads(routes["init"].calls.last.request.content)["post_info"]["privacy_level"] == (
        "PUBLIC_TO_EVERYONE")
    assert result.external_post_id == "7300000000000000001"
    assert result.external_url == "https://www.tiktok.com/@klip.horor/video/7300000000000000001"
    assert result.posted_as_private is False


@respx.mock
def test_unknown_visibility_is_posted_private(video):
    """Batas gagal diambil saat dialog dibuka → visibilitas kosong, jangan sampai jadi publik."""
    routes = mock_api(creator="creator_public")
    publisher(audited=True).publish(request(video(1000), visibility=None), Store().as_store(),
                                    Hooks().as_hooks())
    assert json.loads(routes["init"].calls.last.request.content)["post_info"]["privacy_level"] == "SELF_ONLY"


@respx.mock
def test_private_chosen_by_user_is_not_reported_as_forced(video):
    mock_api(creator="creator_public")
    result = publisher(audited=True).publish(request(video(1000), visibility="private"),
                                             Store().as_store(), Hooks().as_hooks())
    assert result.posted_as_private is False


@respx.mock
@pytest.mark.parametrize(("over", "message"), [
    ({"duration_ms": 301_000}, "Durasi klip melebihi batas TikTok akun ini (300 detik)."),
    ({"description": "a" * 2199 + "😱"}, "Caption, hashtag, dan template melebihi batas TikTok (2200 karakter)."),
    ({"visibility": "followers"}, "Visibilitas ini tidak diizinkan akun TikTok kamu. Pilih visibilitas lain."),
])
def test_invalid_post_is_rejected_before_init(video, over, message):
    routes = mock_api(creator="creator_public")
    with pytest.raises(PublisherError) as exc:
        publisher(audited=True).publish(request(video(1000), **over), Store().as_store(), Hooks().as_hooks())
    assert str(exc.value) == message and not routes["init"].called


@respx.mock
def test_tc059_unaudited_client_message(video):
    routes = mock_api(creator="creator_public")
    routes["init"].mock(return_value=httpx.Response(403, json=fixture("unaudited")))
    with pytest.raises(PublisherError) as exc:
        publisher().publish(request(video(1000)), Store().as_store(), Hooks().as_hooks())
    assert str(exc.value) == ("Aplikasi TikTok kamu belum diaudit: akun harus private, "
                              "atau pakai unggah manual.")
    assert not isinstance(exc.value, (PublisherAuthError, PublisherTransientError))


@respx.mock
@pytest.mark.parametrize(("http", "code", "error", "message"), [
    (200, "spam_risk_too_many_posts", PublisherError, "Batas posting harian TikTok tercapai"),
    (403, "reached_active_user_cap", PublisherError, "Kuota pengguna harian"),
    (401, "scope_not_authorized", PublisherAuthError, None),
    (429, "rate_limit_exceeded", PublisherTransientError, None),
    (500, "internal_error", PublisherTransientError, None),
    (400, "kode_baru", PublisherError, r"TikTok menolak permintaan \(kode_baru\)\."),
])
def test_error_codes_map_to_error_class(video, http, code, error, message):
    respx.post(f"{API}/post/publish/creator_info/query/").mock(
        return_value=httpx.Response(http, json={"data": {}, "error": {"code": code, "message": "x"}}))
    with pytest.raises(PublisherError, match=message) as exc:
        publisher().publish(request(video(1000)), Store().as_store(), Hooks().as_hooks())
    assert type(exc.value) is error


@respx.mock
def test_failed_processing_reports_reason(video):
    mock_api(status=("status_failed",))
    with pytest.raises(PublisherError, match="Frame rate video"):
        publisher().publish(request(video(1000)), Store().as_store(), Hooks().as_hooks())


@respx.mock
def test_status_error_while_processing_does_not_abort(video):
    routes = mock_api()
    routes["status"].mock(side_effect=[httpx.Response(503), httpx.ConnectError("x"),
                                       ok("status_complete_private")])
    result = publisher().publish(request(video(1000)), Store().as_store(), Hooks().as_hooks())
    assert result.external_post_id == PUBLISH_ID


@respx.mock
def test_processing_timeout_warns_about_possible_post(video, monkeypatch):
    routes = mock_api()
    routes["status"].mock(return_value=ok("status_processing"))
    monkeypatch.setattr(tiktok, "PUBLISH_TIMEOUT_S", -1)
    with pytest.raises(PublisherError, match="tetap bisa terposting") as exc:
        publisher().publish(request(video(1000)), Store().as_store(), Hooks().as_hooks())
    assert not isinstance(exc.value, PublisherTransientError)


@respx.mock
def test_cancel_between_chunks_stops_before_post(video):
    routes = mock_api()
    hooks = Hooks()

    def cancel(_request):
        hooks.cancelled = True
        return httpx.Response(206)

    routes["put"].mock(side_effect=cancel)
    with pytest.raises(JobCancelled):
        publisher().publish(request(video(25 * MB)), Store().as_store(), hooks.as_hooks())
    assert routes["put"].call_count == 1


@respx.mock
def test_cancel_after_upload_warns_about_possible_post(video):
    routes = mock_api()
    hooks = Hooks()

    def processing(_request):
        hooks.cancelled = True
        return ok("status_processing")

    routes["status"].mock(side_effect=processing)
    with pytest.raises(PublisherError, match="tetap bisa terposting"):
        publisher().publish(request(video(1000)), Store().as_store(), hooks.as_hooks())


# --- draf (aplikasi belum diaudit) --------------------------------------------

def send_draft(path, hooks=None, **over):
    return publisher(audited=False).publish(request(path, visibility=None, **over), Store().as_store(),
                                            (hooks or Hooks()).as_hooks())


@respx.mock
def test_unaudited_sends_draft_to_inbox(video):
    routes = mock_api(status=("status_processing", "status_inbox"))
    path = video(3 * MB)
    hooks = Hooks()
    # Caption tidak ikut dikirim, jadi panjangnya tidak menghalangi.
    result = send_draft(path, hooks, description="a" * 3000)
    assert json.loads(routes["draft"].calls.last.request.content) == {
        "source_info": {"source": "FILE_UPLOAD", "video_size": 3 * MB, "chunk_size": 3 * MB,
                        "total_chunk_count": 1}}
    assert routes["put"].calls.last.request.content == path.read_bytes()
    assert (result.draft, result.external_post_id, result.external_url, result.posted_as_private) == (
        True, PUBLISH_ID, None, False)
    assert hooks.state["platform_publish_id"] == PUBLISH_ID
    assert not routes["init"].called and not routes["creator"].called


@respx.mock
def test_retry_of_delivered_draft_does_not_send_twice(video):
    routes = mock_api(status=("status_inbox",))
    result = send_draft(video(1000), platform_publish_id="v_inbox_lama")
    assert result.draft is True and result.external_post_id == "v_inbox_lama"
    assert not routes["draft"].called and not routes["put"].called


@respx.mock
def test_draft_longer_than_ten_minutes_is_rejected_before_init(video):
    routes = mock_api()
    with pytest.raises(PublisherError, match=r"\(600 detik\)"):
        send_draft(video(1000), duration_ms=601_000)
    assert not routes["draft"].called


@respx.mock
def test_too_many_pending_drafts_message(video):
    routes = mock_api()
    routes["draft"].mock(return_value=httpx.Response(403, json={
        "error": {"code": "spam_risk_too_many_pending_share", "message": "x"}}))
    with pytest.raises(PublisherError, match="5 draf"):
        send_draft(video(1000))


@respx.mock
def test_draft_timeout_warns_about_possible_draft(video, monkeypatch):
    routes = mock_api()
    routes["status"].mock(return_value=ok("status_processing"))
    monkeypatch.setattr(tiktok, "PUBLISH_TIMEOUT_S", -1)
    with pytest.raises(PublisherError, match="masuk sebagai draf"):
        send_draft(video(1000))


# --- melanjutkan tanpa memposting dobel ---------------------------------------

def processing(uploaded: int) -> httpx.Response:
    body = fixture("status_processing")
    body["data"]["uploaded_bytes"] = uploaded
    return httpx.Response(200, json=body)


@respx.mock
def test_lost_response_of_last_chunk_does_not_post_twice(video):
    routes = mock_api()
    routes["put"].mock(side_effect=httpx.ReadTimeout("x"))
    path = video(1000)
    hooks = Hooks()
    with pytest.raises(PublisherTransientError):
        publisher().publish(request(path), Store().as_store(), hooks.as_hooks())

    routes["status"].mock(side_effect=[processing(1000), ok("status_complete_private")])
    result = publisher().publish(request(path, **hooks.state), Store().as_store(), hooks.as_hooks())
    assert result.external_post_id == PUBLISH_ID
    assert routes["init"].call_count == 1 and routes["put"].call_count == 1


@respx.mock
def test_interrupted_upload_resumes_at_missing_chunk(video):
    routes = mock_api()
    routes["status"].mock(side_effect=[processing(10 * MB), ok("status_complete_private")])
    publisher().publish(request(video(35 * MB), platform_publish_id=PUBLISH_ID,
                                resumable_session_url=UPLOAD_URL), Store().as_store(), Hooks().as_hooks())
    assert not routes["init"].called
    assert [c.request.headers["Content-Range"] for c in routes["put"].calls] == [
        f"bytes {10 * MB}-{20 * MB - 1}/{35 * MB}", f"bytes {20 * MB}-{35 * MB - 1}/{35 * MB}"]


@respx.mock
def test_expired_upload_url_starts_over(video):
    routes = mock_api()
    routes["status"].mock(return_value=processing(0))
    routes["put"].mock(return_value=httpx.Response(403))
    hooks = Hooks()
    with pytest.raises(PublisherTransientError):
        publisher().publish(request(video(1000), platform_publish_id=PUBLISH_ID,
                                    resumable_session_url=UPLOAD_URL), Store().as_store(), hooks.as_hooks())
    assert hooks.state == {"platform_publish_id": None, "resumable_session_url": None}


@respx.mock
def test_rejected_resume_of_complete_upload_keeps_waiting(video):
    """`uploaded_bytes` terlambat diperbarui: PUT ditolak, tetapi berkas ternyata sudah lengkap."""
    routes = mock_api()
    routes["status"].mock(side_effect=[processing(0), processing(1000), ok("status_complete_private")])
    routes["put"].mock(return_value=httpx.Response(404))
    result = publisher().publish(request(video(1000), platform_publish_id=PUBLISH_ID,
                                         resumable_session_url=UPLOAD_URL), Store().as_store(),
                                 Hooks().as_hooks())
    assert result.external_post_id == PUBLISH_ID and not routes["init"].called


@respx.mock
@pytest.mark.parametrize("first", [
    ok("status_failed"), processing(0),
    httpx.Response(400, json={"data": {}, "error": {"code": "invalid_publish_id", "message": ""}})])
def test_retry_with_unfinished_old_publish_id_posts_again(video, first):
    routes = mock_api()
    routes["status"].mock(side_effect=[first, ok("status_complete_private")])
    publisher().publish(request(video(1000), platform_publish_id="v_pub_lama"), Store().as_store(),
                        Hooks().as_hooks())
    assert routes["init"].call_count == 1


@respx.mock
def test_retry_with_already_published_id_does_not_post(video):
    routes = mock_api()
    result = publisher().publish(request(video(1000), platform_publish_id="v_pub_lama"), Store().as_store(),
                                 Hooks().as_hooks())
    assert result.external_post_id == "v_pub_lama"
    assert not routes["init"].called and not routes["put"].called
