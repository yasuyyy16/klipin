"""Pilih adapter `Publisher` per Platform Tujuan dan tentukan apakah platform siap dihubungkan."""

from collections.abc import Callable

from klipin.config import Config, get_config
from klipin.publishing.base import Publisher
from klipin.publishing.facebook import FacebookPublisher
from klipin.publishing.fake import FakePublisher
from klipin.publishing.instagram import InstagramPublisher
from klipin.publishing.tiktok import TikTokPublisher
from klipin.publishing.youtube import YouTubePublisher

PLATFORM_NAMES = {"youtube": "YouTube", "tiktok": "TikTok", "instagram": "Instagram",
                  "facebook": "Facebook"}
CREDENTIAL_ENV = {
    "youtube": ("GOOGLE_OAUTH_CLIENT_ID", "GOOGLE_OAUTH_CLIENT_SECRET"),
    "tiktok": ("TIKTOK_CLIENT_KEY", "TIKTOK_CLIENT_SECRET"),
    "instagram": ("META_APP_ID", "META_APP_SECRET"),
    "facebook": ("META_APP_ID", "META_APP_SECRET"),
}


def _youtube(cfg: Config) -> Publisher:
    secret = cfg.google_oauth_client_secret
    return YouTubePublisher(cfg.google_oauth_client_id or "", secret.get_secret_value() if secret else "")


def _tiktok(cfg: Config) -> Publisher:
    secret = cfg.tiktok_client_secret
    return TikTokPublisher(cfg.tiktok_client_key or "", secret.get_secret_value() if secret else "",
                           audited=cfg.tiktok_app_audited)


def _meta(adapter: Callable[[str, str], Publisher]) -> Callable[[Config], Publisher]:
    def build(cfg: Config) -> Publisher:
        secret = cfg.meta_app_secret
        return adapter(cfg.meta_app_id or "", secret.get_secret_value() if secret else "")

    return build


ADAPTERS: dict[str, Callable[[Config], Publisher]] = {
    "youtube": _youtube,
    "tiktok": _tiktok,
    "instagram": _meta(InstagramPublisher),
    "facebook": _meta(FacebookPublisher),
}


def credentials_present(cfg: Config, platform: str) -> bool:
    ident, secret = {
        "youtube": (cfg.google_oauth_client_id, cfg.google_oauth_client_secret),
        "tiktok": (cfg.tiktok_client_key, cfg.tiktok_client_secret),
        "instagram": (cfg.meta_app_id, cfg.meta_app_secret),
        "facebook": (cfg.meta_app_id, cfg.meta_app_secret),
    }[platform]
    return bool(ident and secret and secret.get_secret_value())


def get_publisher(platform: str, cfg: Config | None = None) -> Publisher | None:
    cfg = cfg or get_config()
    if cfg.klipin_providers == "fake":
        return FakePublisher(platform)
    factory = ADAPTERS.get(platform)
    return factory(cfg) if factory else None


def is_platform_configured(cfg: Config, platform: str) -> bool:
    return credentials_present(cfg, platform) and get_publisher(platform, cfg) is not None


def redirect_uri(cfg: Config, platform: str) -> str:
    return f"{cfg.klipin_oauth_redirect_base.rstrip('/')}/oauth/callback/{platform}"


def setup_hint(cfg: Config, platform: str) -> str | None:
    if get_publisher(platform, cfg) is None:
        return f"Unggah otomatis {PLATFORM_NAMES[platform]} belum tersedia di versi ini."
    if not credentials_present(cfg, platform):
        ident, secret = CREDENTIAL_ENV[platform]
        return (f"Isi {ident} dan {secret} di file .env, daftarkan {redirect_uri(cfg, platform)} sebagai alamat "
                "callback di aplikasi developer kamu, lalu jalankan ulang Klipin.")
    return None
