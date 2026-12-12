"""`FakePublisher` untuk `KLIPIN_PROVIDERS=fake`: tanpa jaringan, OAuth langsung kembali ke callback.

Penanda di caption untuk tes & E2E: `[fake-auth]` → error otorisasi, `[fake-gagal]` → gagal permanen.
"""

from typing import Any
from urllib.parse import urlencode

from klipin.publishing.base import (
    Limits,
    OAuthResult,
    OAuthTarget,
    PublisherAuthError,
    PublisherError,
    PublishHooks,
    PublishRequest,
    PublishResult,
)

GB = 1024**3
FAKE_CODE = "fake-code"
LIMITS = {
    "youtube": Limits(180, 256 * GB, 5000, 100, ["private"], "Project API belum diaudit YouTube"),
    "tiktok": Limits(600, 4 * GB, 2000, None, ["private"], "Aplikasi TikTok kamu belum diaudit"),
    "instagram": Limits(900, 1 * GB, 2000, None, []),
    "facebook": Limits(90, 1 * GB, 2000, None, []),
}
ACCOUNTS = {
    "youtube": ("fake-yt-channel", "Kanal Palsu", None),
    "tiktok": ("fake-tt-openid", "akun_palsu_tiktok", None),
    "instagram": ("fake-meta-user", "Pengguna Meta Palsu",
                  [OAuthTarget("333", "akun_palsu_ig", {"ig_user_id": "333"})]),
    "facebook": ("fake-meta-user", "Pengguna Meta Palsu",
                 [OAuthTarget("111", "Halaman Palsu A", {"page_token": "pt-111"}),
                  OAuthTarget("222", "Halaman Palsu B", {"page_token": "pt-222"})]),
}
POST_URLS = {
    "youtube": "https://youtu.be/{id}",
    "tiktok": "https://www.tiktok.com/@akun_palsu_tiktok/video/{id}",
    "instagram": "https://www.instagram.com/reel/{id}",
    "facebook": "https://www.facebook.com/reel/{id}",
}


class FakePublisher:
    def __init__(self, platform: str) -> None:
        self.platform = platform

    def limits(self, tokens: dict[str, Any] | None) -> Limits:
        return LIMITS[self.platform]

    def authorize_url(self, state: str, code_challenge: str, redirect_uri: str) -> str:
        return f"{redirect_uri}?{urlencode({'code': FAKE_CODE, 'state': state})}"

    def finish_oauth(self, code: str, code_verifier: str, redirect_uri: str) -> OAuthResult:
        if code != FAKE_CODE:
            raise PublisherError("Kode otorisasi tidak valid.")
        account_id, name, targets = ACCOUNTS[self.platform]
        return OAuthResult(external_account_id=account_id, display_name=name,
                           scopes=["fake.upload"], tokens={"access_token": f"tok-{self.platform}"},
                           targets=list(targets) if targets else None)

    def publish(self, request: PublishRequest, tokens: dict[str, Any],
                hooks: PublishHooks) -> PublishResult:
        if "[fake-auth]" in request.caption:
            raise PublisherAuthError("Token ditolak (palsu).")
        if "[fake-gagal]" in request.caption:
            raise PublisherError("Unggahan ditolak platform (palsu).")
        hooks.save_state(platform_publish_id=f"fake-pub-{request.upload_id}")
        hooks.progress(50, "Mengunggah")
        hooks.progress(90, "Memproses di platform")
        post_id = f"fake-{self.platform}-{request.upload_id}"
        return PublishResult(external_post_id=post_id,
                             external_url=POST_URLS[self.platform].format(id=post_id),
                             posted_as_private=LIMITS[self.platform].forced_private_reason is not None)

    def revoke(self, tokens: dict[str, Any]) -> None:
        return None
