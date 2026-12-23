"""Hubungkan Akun Unggah (FR-019, INT-06): state OAuth sekali pakai, pilih target, simpan & putuskan akun.

`state`, PKCE verifier, dan token sementara Facebook/Instagram hanya di memori proses API
selama 10 menit (keputusan #91).
"""

import base64
import hashlib
import secrets
import threading
import time
from dataclasses import dataclass
from typing import Any

import structlog
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.orm import Session

from klipin.api.errors import ApiError
from klipin.config import Config
from klipin.db.models import Upload, UploadAccount, utcnow
from klipin.publishing import registry, tokens
from klipin.publishing.base import OAuthResult, OAuthTarget, PublisherError, PublisherSetupError

log = structlog.get_logger(__name__)

PLATFORMS = tuple(registry.PLATFORM_NAMES)
TTL_S = 600
SETTINGS_URL = "/#/settings?tab=accounts"
NO_TARGET_ERRORS = {"youtube": "no_yt_channel", "instagram": "no_ig_professional",
                    "facebook": "no_fb_page"}
MSG_TARGETS_EXPIRED = "Waktu memilih sudah habis. Ulangi Hubungkan."


class OAuthStateError(Exception):
    pass


@dataclass
class _Pending:
    platform: str
    verifier: str
    expires: float
    client: dict[str, str]


@dataclass
class _PendingTargets:
    result: OAuthResult
    expires: float


_lock = threading.Lock()
_states: dict[str, _Pending] = {}
_targets: dict[str, _PendingTargets] = {}


def _purge(now: float) -> None:
    for store in (_states, _targets):
        for key in [k for k, v in store.items() if v.expires < now]:
            del store[key]


def reset() -> None:
    with _lock:
        _states.clear()
        _targets.clear()


def _publisher(cfg: Config, platform: str):
    publisher = registry.get_publisher(platform, cfg)
    if publisher is None or not registry.is_platform_configured(cfg, platform):
        raise ApiError(409, "PLATFORM_NOT_CONFIGURED",
                       registry.setup_hint(cfg, platform) or "Platform belum dikonfigurasi.")
    return publisher


def _with_client(cfg: Config, client: dict[str, str]) -> Config:
    """`cfg` dengan client Google milik satu akun menggantikan yang di `.env` (K-112)."""
    if not client:
        return cfg
    return cfg.model_copy(update={"google_oauth_client_id": client["client_id"],
                                  "google_oauth_client_secret": SecretStr(client["client_secret"])})


def saved_client(session: Session, platform: str, account_id: int) -> dict[str, str]:
    """Client Google yang disimpan bersama token akun ini; kosong berarti memakai `.env`."""
    account = _account_or_404(session, account_id)
    if account.platform != platform:
        raise ApiError(404, "NOT_FOUND", "Akun Unggah tidak ditemukan.")
    saved = tokens.load_tokens(account.keyring_ref) or {}
    return {k: saved[k] for k in ("client_id", "client_secret") if k in saved}


def start(cfg: Config, platform: str, client: dict[str, str] | None = None) -> str:
    client = client or {}
    publisher = _publisher(_with_client(cfg, client), platform)
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    with _lock:
        _purge(time.monotonic())
        _states[state] = _Pending(platform, verifier, time.monotonic() + TTL_S, client)
    return publisher.authorize_url(state, challenge.decode(), registry.redirect_uri(cfg, platform))


def _take_state(platform: str, state: str | None) -> _Pending:
    with _lock:
        _purge(time.monotonic())
        pending = _states.pop(state, None) if state else None
    if pending is None or pending.platform != platform:
        raise OAuthStateError
    return pending


def callback(session: Session, cfg: Config, platform: str, *, code: str | None,
             state: str | None, error: str | None) -> str:
    """Kembalikan URL tujuan redirect; `OAuthStateError` bila `state` tidak valid."""
    pending = _take_state(platform, state)
    if error or not code:
        return f"{SETTINGS_URL}&error={'cancelled' if error == 'access_denied' else 'failed'}"
    try:
        publisher = _publisher(_with_client(cfg, pending.client), platform)
        result = publisher.finish_oauth(code, pending.verifier, registry.redirect_uri(cfg, platform))
        result.tokens.update(pending.client)
    except (ApiError, PublisherError) as exc:
        log.warning("oauth gagal", platform=platform, error=str(exc))
        reason = exc.code if isinstance(exc, PublisherSetupError) else "failed"
        return f"{SETTINGS_URL}&error={reason}"

    if result.targets is not None:
        if not result.targets:
            return f"{SETTINGS_URL}&error={NO_TARGET_ERRORS[platform]}"
        if platform == "instagram" and len(result.targets) == 1:
            return _finish_save(session, platform, result, result.targets[0])
        with _lock:
            _targets[platform] = _PendingTargets(result, time.monotonic() + TTL_S)
        return f"{SETTINGS_URL}&{'select_ig' if platform == 'instagram' else 'select_page'}=1"
    return _finish_save(session, platform, result, None)


def _finish_save(session: Session, platform: str, result: OAuthResult,
                 target: OAuthTarget | None) -> str:
    try:
        save_account(session, platform, result, target)
    except tokens.TokenStoreUnavailable:
        return f"{SETTINGS_URL}&error=keyring"
    return f"{SETTINGS_URL}&connected={platform}"


def _pending_targets(platform: str) -> OAuthResult:
    with _lock:
        _purge(time.monotonic())
        pending = _targets.get(platform)
    if pending is None:
        raise ApiError(409, "INVALID_STATE", MSG_TARGETS_EXPIRED)
    return pending.result


def list_targets(platform: str) -> dict[str, Any]:
    result = _pending_targets(platform)
    return {"targets": [{"id": t.id, "name": t.name} for t in result.targets or []]}


def choose_target(session: Session, platform: str, target_id: str) -> dict[str, Any]:
    result = _pending_targets(platform)
    target = next((t for t in result.targets or [] if t.id == target_id), None)
    if target is None:
        msg = "Pilihan tidak ada di daftar."
        raise ApiError(400, "VALIDATION_ERROR", msg, {"target_id": msg})
    try:
        account = save_account(session, platform, result, target)
    except tokens.TokenStoreUnavailable as exc:
        raise ApiError(409, "INVALID_STATE", str(exc)) from exc
    with _lock:
        _targets.pop(platform, None)
    return account_dict(account)


def _has_uploads(session: Session, account_id: int) -> bool:
    return session.scalar(select(Upload.id).where(Upload.upload_account_id == account_id)
                          .limit(1)) is not None


def _drop_account(session: Session, account: UploadAccount) -> None:
    """Token dihapus; record dipertahankan sebagai `disconnected` bila punya riwayat Unggahan."""
    platform = account.platform
    tokens.delete_tokens(account.keyring_ref)
    if _has_uploads(session, account.id):
        account.account_status = "disconnected"
        account.is_default = 0
    else:
        session.delete(account)
    session.flush()
    _ensure_default(session, platform)


def _ensure_default(session: Session, platform: str) -> None:
    """Platform yang punya akun selalu punya satu akun bawaan: yang terhubung paling lama."""
    accounts = active_accounts(session, platform)
    if accounts and not accounts[0].is_default:
        min(accounts, key=lambda a: (a.account_status, a.id)).is_default = 1
        session.flush()


def save_account(session: Session, platform: str, result: OAuthResult,
                 target: OAuthTarget | None) -> UploadAccount:
    # Satu login Meta bisa punya banyak Halaman/akun IG: identitas akun adalah tujuannya.
    external_id = target.id if target else result.external_account_id
    ref = tokens.keyring_ref(platform, external_id)
    tokens.save_tokens(ref, {**result.tokens, **(target.tokens if target else {})})
    account = session.scalar(select(UploadAccount).where(
        UploadAccount.platform == platform, UploadAccount.external_account_id == external_id))
    if account is None:
        account = UploadAccount(platform=platform, external_account_id=external_id)
        session.add(account)
    account.target_id = target.id if target else None
    account.display_name = target.name if target else result.display_name
    account.keyring_ref = ref
    account.scopes = " ".join(result.scopes)
    account.account_status = "connected"
    account.token_expires_at = result.token_expires_at
    account.connected_at = utcnow()
    account.last_error = None
    session.flush()
    _ensure_default(session, platform)
    session.commit()
    session.refresh(account)
    return account


def account_dict(account: UploadAccount) -> dict[str, Any]:
    return {"id": account.id, "platform": account.platform, "display_name": account.display_name,
            "target_id": account.target_id, "account_status": account.account_status,
            "token_expires_at": account.token_expires_at, "connected_at": account.connected_at,
            "last_error": account.last_error, "is_default": bool(account.is_default)}


def active_accounts(session: Session, platform: str) -> list[UploadAccount]:
    """Akun `connected` dan `needs_reauth`; akun bawaan paling depan."""
    return list(session.scalars(select(UploadAccount).where(
        UploadAccount.platform == platform,
        UploadAccount.account_status.in_(("connected", "needs_reauth")))
        .order_by(UploadAccount.is_default.desc(), UploadAccount.id)))


def set_default(session: Session, account_id: int) -> dict[str, Any]:
    account = _account_or_404(session, account_id)
    if account.account_status == "disconnected":
        raise ApiError(409, "INVALID_STATE", "Akun ini sudah diputus. Hubungkan lagi dulu.")
    for other in active_accounts(session, account.platform):
        other.is_default = 0
    session.flush()  # index unik: lepas bawaan lama sebelum memasang yang baru
    account.is_default = 1
    session.commit()
    return account_dict(account)


def _account_or_404(session: Session, account_id: int) -> UploadAccount:
    account = session.get(UploadAccount, account_id)
    if account is None:
        raise ApiError(404, "NOT_FOUND", "Akun Unggah tidak ditemukan.")
    return account


def platform_limits(cfg: Config, account: UploadAccount) -> dict | None:
    platform = account.platform
    publisher = registry.get_publisher(platform, cfg)
    if publisher is None or account.account_status != "connected":
        return None
    try:
        return publisher.limits(tokens.store(account.keyring_ref)).as_dict()
    except PublisherError as exc:  # mis. info kreator TikTok gagal diambil
        log.warning("limits platform gagal", platform=platform, error=str(exc))
        return None


def list_accounts(session: Session, cfg: Config) -> dict[str, Any]:
    platforms = []
    for platform in PLATFORMS:
        configured = registry.is_platform_configured(cfg, platform)
        platforms.append({
            "platform": platform,
            "configured": configured,
            "accounts": [{**account_dict(a), "limits": platform_limits(cfg, a) if configured else None}
                         for a in active_accounts(session, platform)],
            "setup_hint": registry.setup_hint(cfg, platform),
        })
    return {"platforms": platforms}


def _google_project(cfg: Config, saved: dict[str, Any]) -> str:
    """Awalan client ID Google adalah nomor project-nya."""
    return (saved.get("client_id") or cfg.google_oauth_client_id or "").split("-")[0]


def _grant_shared(session: Session, cfg: Config, account: UploadAccount, saved: dict[str, Any]) -> bool:
    """Google dan Meta memberi izin per pengguna, jadi mencabutnya ikut mematikan akun lain milik
    pengguna yang sama. Pengguna Google tidak diketahui (tanpa scope profil): anggap sama bila project-nya sama."""
    if account.platform == "tiktok":
        return False
    others = [tokens.load_tokens(a.keyring_ref) or {} for a in active_accounts(session, account.platform)
              if a.id != account.id]
    if account.platform == "youtube":
        return any(_google_project(cfg, o) == _google_project(cfg, saved) for o in others)
    return any(saved.get("user_id") in (None, o.get("user_id")) for o in others)


def disconnect(session: Session, cfg: Config, account_id: int) -> dict[str, Any]:
    account = _account_or_404(session, account_id)
    publisher = registry.get_publisher(account.platform, cfg)
    saved = tokens.load_tokens(account.keyring_ref)
    if publisher is not None and saved and not _grant_shared(session, cfg, account, saved):
        try:
            publisher.revoke(tokens.store(account.keyring_ref))
        except Exception as exc:  # noqa: BLE001 - pencabutan di platform best-effort
            log.warning("cabut token gagal", platform=account.platform, error=str(exc))
    _drop_account(session, account)
    session.commit()
    return {"disconnected": True}
