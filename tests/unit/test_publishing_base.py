"""Kerangka Publisher (FR-019, FR-020): registri, penyimpanan token di keyring, FakePublisher."""

import pytest

from klipin.config import get_config
from klipin.publishing import registry, tokens
from klipin.publishing.base import (
    PublisherAuthError,
    PublisherError,
    PublishHooks,
    PublishRequest,
    TokenStore,
)
from klipin.publishing.fake import FakePublisher

STORE = TokenStore(load=lambda: {"access_token": "a"}, save=lambda t: None)


@pytest.fixture
def creds(monkeypatch):
    for key, val in (("GOOGLE_OAUTH_CLIENT_ID", "gid"), ("GOOGLE_OAUTH_CLIENT_SECRET", "gsec"),
                     ("META_APP_ID", "mid"), ("META_APP_SECRET", "msec")):
        monkeypatch.setenv(key, val)
    get_config.cache_clear()
    yield
    get_config.cache_clear()


def test_platform_needs_credentials_even_in_fake_mode(home, creds):
    cfg = get_config()
    assert registry.is_platform_configured(cfg, "youtube")
    assert registry.is_platform_configured(cfg, "facebook")
    assert not registry.is_platform_configured(cfg, "tiktok")
    assert registry.setup_hint(cfg, "tiktok") == (
        "Isi TIKTOK_CLIENT_KEY dan TIKTOK_CLIENT_SECRET di file .env, daftarkan "
        "http://localhost:8765/oauth/callback/tiktok sebagai alamat callback di aplikasi developer kamu, "
        "lalu jalankan ulang Klipin.")
    assert registry.setup_hint(cfg, "youtube") is None


def test_real_mode_without_adapter_is_not_configured(home, creds, monkeypatch):
    monkeypatch.delitem(registry.ADAPTERS, "youtube")
    monkeypatch.setenv("KLIPIN_PROVIDERS", "real")
    get_config.cache_clear()
    cfg = get_config()
    assert registry.get_publisher("youtube", cfg) is None
    assert not registry.is_platform_configured(cfg, "youtube")
    assert registry.setup_hint(cfg, "youtube") == "Unggah otomatis YouTube belum tersedia di versi ini."


def test_tokens_roundtrip_in_keyring(memory_keyring):
    ref = tokens.keyring_ref("youtube", "UC123")
    assert ref == "klipin/youtube/UC123"
    tokens.save_tokens(ref, {"access_token": "a", "refresh_token": "r"})
    assert tokens.load_tokens(ref) == {"access_token": "a", "refresh_token": "r"}
    tokens.delete_tokens(ref)
    assert tokens.load_tokens(ref) is None
    tokens.delete_tokens(ref)  # sudah tidak ada: tidak error


def test_tokens_refused_without_keyring(monkeypatch):
    monkeypatch.setattr(tokens, "keyring_available", lambda: False)
    with pytest.raises(tokens.TokenStoreUnavailable):
        tokens.save_tokens("klipin/youtube/x", {"access_token": "a"})


def test_token_store_reports_save_failure_as_publisher_error(memory_keyring, monkeypatch):
    store = tokens.store("klipin/tiktok/x")
    store.save({"access_token": "a"})
    assert store.load() == {"access_token": "a"}
    monkeypatch.setattr(tokens, "keyring_available", lambda: False)
    with pytest.raises(PublisherError, match="Keyring OS tidak tersedia"):
        store.save({"access_token": "b"})


def test_tiktok_adapter_is_registered_and_defaults_to_unaudited(home, monkeypatch):
    monkeypatch.setenv("KLIPIN_PROVIDERS", "real")
    monkeypatch.setenv("TIKTOK_CLIENT_KEY", "")
    monkeypatch.setenv("TIKTOK_CLIENT_SECRET", "")
    monkeypatch.delenv("TIKTOK_APP_AUDITED", raising=False)
    get_config.cache_clear()
    publisher = registry.get_publisher("tiktok", get_config())
    assert publisher.platform == "tiktok" and publisher.audited is False


def _request(caption: str = "halo", visibility: str | None = "private") -> PublishRequest:
    return PublishRequest(upload_id=7, platform="youtube", file_path="x.mp4", file_bytes=10,
                          duration_ms=30_000, title="Judul", caption=caption, hashtags=["#a"],
                          description=caption + "\n\n#a", visibility=visibility, target_id=None)


def test_fake_publisher_oauth_and_publish():
    pub = FakePublisher("facebook")
    url = pub.authorize_url("st4te", "chal", "http://localhost:8765/oauth/callback/facebook")
    assert url == "http://localhost:8765/oauth/callback/facebook?code=fake-code&state=st4te"
    result = pub.finish_oauth("fake-code", "verifier", "http://localhost:8765/oauth/callback/facebook")
    assert [t.id for t in result.targets] == ["111", "222"]
    with pytest.raises(PublisherError):
        pub.finish_oauth("kode-lain", "verifier", "http://x")

    saved: dict = {}
    hooks = PublishHooks(progress=lambda pct, stage: None,
                         save_state=lambda **kw: saved.update(kw),
                         should_cancel=lambda: False)
    res = FakePublisher("youtube").publish(_request(), STORE, hooks)
    assert res.external_post_id == "fake-youtube-7"
    assert res.posted_as_private is False
    assert saved == {"platform_publish_id": "fake-pub-7"}


def test_fake_publisher_failure_markers():
    hooks = PublishHooks(progress=lambda *a: None, save_state=lambda **kw: None,
                         should_cancel=lambda: False)
    with pytest.raises(PublisherAuthError):
        FakePublisher("youtube").publish(_request("x [fake-auth]"), STORE, hooks)
    with pytest.raises(PublisherError, match="Unggahan ditolak platform"):
        FakePublisher("youtube").publish(_request("x [fake-gagal]"), STORE, hooks)


def test_limits_shape():
    lim = FakePublisher("youtube").limits(None).as_dict()
    assert lim == {"max_duration_s": 180, "max_bytes": 256 * 1024**3, "caption_max": 5000,
                   "title_max": 100, "visibility_options": ["private", "unlisted", "public"],
                   "draft": False}
