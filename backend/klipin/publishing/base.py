"""Antarmuka `Publisher` untuk Mode Unggah `auto` (ADR-008, 07-integrasi.md pola umum unggah otomatis)."""

from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import Any, Protocol


class PublisherError(Exception):
    """Gagal permanen: pesan (Bahasa Indonesia) ditampilkan apa adanya, tanpa coba ulang."""


class PublisherSetupError(PublisherError):
    """Salah langkah saat Hubungkan yang bisa dibetulkan Pengguna; `code` dipakai P-07 (`?error=`)."""

    def __init__(self, message: str, code: str) -> None:
        super().__init__(message)
        self.code = code


class PublisherAuthError(PublisherError):
    """Token ditolak/kedaluwarsa: Akun Unggah ditandai `needs_reauth`."""


class PublisherTransientError(PublisherError):
    """Jaringan/5xx/429: boleh dicoba ulang dari bagian terakhir yang berhasil."""


@dataclass(frozen=True)
class Limits:
    max_duration_s: int
    max_bytes: int
    caption_max: int
    title_max: int | None
    visibility_options: list[str]
    draft: bool = False  # Klip masuk sebagai draf; Pengguna menyelesaikan posting di aplikasi platform

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class OAuthTarget:
    """Halaman Facebook / akun Instagram Professional yang bisa dipilih setelah OAuth."""

    id: str
    name: str
    tokens: dict[str, Any] = field(default_factory=dict)


@dataclass
class OAuthResult:
    external_account_id: str
    display_name: str
    scopes: list[str]
    tokens: dict[str, Any]
    token_expires_at: str | None = None
    # None = tidak perlu memilih target (YouTube, TikTok)
    targets: list[OAuthTarget] | None = None


@dataclass(frozen=True)
class PublishRequest:
    upload_id: int
    platform: str
    file_path: str
    file_bytes: int
    duration_ms: int
    title: str | None
    caption: str
    hashtags: list[str]
    description: str  # caption + hashtag + template, siap kirim
    visibility: str | None
    target_id: str | None
    platform_publish_id: str | None = None
    resumable_session_url: str | None = None
    layout_preset: str | None = None  # kode Preset Layout atau "faceless", untuk kategori YouTube


@dataclass(frozen=True)
class TokenStore:
    """Token satu Akun Unggah di keyring; hasil refresh wajib langsung disimpan lewat `save`."""

    load: Callable[[], dict[str, Any] | None]
    save: Callable[[dict[str, Any]], None]


@dataclass(frozen=True)
class PublishHooks:
    progress: Callable[[int, str], None]
    save_state: Callable[..., None]  # platform_publish_id=…, resumable_session_url=…
    should_cancel: Callable[[], bool]


@dataclass(frozen=True)
class PublishResult:
    external_post_id: str
    external_url: str | None
    posted_as_private: bool  # platform yang memaksa, bukan pilihan Pengguna
    draft: bool = False


class Publisher(Protocol):
    platform: str

    def limits(self, store: TokenStore) -> Limits: ...

    def authorize_url(self, state: str, code_challenge: str, redirect_uri: str) -> str: ...

    def finish_oauth(self, code: str, code_verifier: str, redirect_uri: str) -> OAuthResult: ...

    def publish(self, request: PublishRequest, store: TokenStore,
                hooks: PublishHooks) -> PublishResult: ...

    def revoke(self, store: TokenStore) -> None: ...
