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


def redirect_uri(cfg: Config, platform: str) -> str:
    return f"{cfg.klipin_oauth_redirect_base.rstrip('/')}/oauth/callback/{platform}"


def _publisher(cfg: Config, platform: str):
    publisher = registry.get_publisher(platform, cfg)
    if publisher is None or not registry.is_platform_configured(cfg, platform):
        raise ApiError(409, "PLATFORM_NOT_CONFIGURED",
                       registry.setup_hint(cfg, platform) or "Platform belum dikonfigurasi.")
    return publisher


def start(cfg: Config, platform: str) -> str:
    publisher = _publisher(cfg, platform)
    state = secrets.token_urlsafe(32)
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    with _lock:
        _purge(time.monotonic())
        _states[state] = _Pending(platform, verifier, time.monotonic() + TTL_S)
    return publisher.authorize_url(state, challenge.decode(), redirect_uri(cfg, platform))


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
        publisher = _publisher(cfg, platform)
        result = publisher.finish_oauth(code, pending.verifier, redirect_uri(cfg, platform))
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
    tokens.delete_tokens(account.keyring_ref)
    if _has_uploads(session, account.id):
        account.account_status = "disconnected"
    else:
        session.delete(account)
    session.flush()


def save_account(session: Session, platform: str, result: OAuthResult,
                 target: OAuthTarget | None) -> UploadAccount:
    ref = tokens.keyring_ref(platform, result.external_account_id)
    tokens.save_tokens(ref, {**result.tokens, **(target.tokens if target else {})})
    # Satu akun aktif per platform: akun lain diputus dulu (keputusan #91).
    others = session.scalars(select(UploadAccount).where(
        UploadAccount.platform == platform,
        UploadAccount.external_account_id != result.external_account_id,
        UploadAccount.account_status != "disconnected"))
    for other in list(others):
        _drop_account(session, other)
    account = session.scalar(select(UploadAccount).where(
        UploadAccount.platform == platform,
        UploadAccount.external_account_id == result.external_account_id))
    if account is None:
        account = UploadAccount(platform=platform, external_account_id=result.external_account_id)
        session.add(account)
    account.target_id = target.id if target else None
    account.display_name = target.name if target else result.display_name
    account.keyring_ref = ref
    account.scopes = " ".join(result.scopes)
    account.account_status = "connected"
    account.token_expires_at = result.token_expires_at
    account.connected_at = utcnow()
    account.last_error = None
    session.commit()
    session.refresh(account)
    return account


def account_dict(account: UploadAccount) -> dict[str, Any]:
    return {"id": account.id, "platform": account.platform, "display_name": account.display_name,
            "target_id": account.target_id, "account_status": account.account_status,
            "token_expires_at": account.token_expires_at, "connected_at": account.connected_at,
            "last_error": account.last_error}


def active_account(session: Session, platform: str) -> UploadAccount | None:
    """Akun yang dipakai platform: `connected`, atau `needs_reauth` bila belum dihubungkan ulang."""
    return session.scalar(select(UploadAccount).where(
        UploadAccount.platform == platform,
        UploadAccount.account_status.in_(("connected", "needs_reauth")))
        .order_by(UploadAccount.account_status, UploadAccount.id.desc()).limit(1))


def platform_limits(cfg: Config, platform: str, account: UploadAccount | None) -> dict | None:
    publisher = registry.get_publisher(platform, cfg)
    if publisher is None or account is None:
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
        account = active_account(session, platform)
        platforms.append({
            "platform": platform,
            "configured": configured,
            "account": account_dict(account) if account else None,
            "limits": platform_limits(cfg, platform, account) if configured else None,
            "setup_hint": registry.setup_hint(cfg, platform),
        })
    return {"platforms": platforms}


def disconnect(session: Session, cfg: Config, account_id: int) -> dict[str, Any]:
    account = session.get(UploadAccount, account_id)
    if account is None:
        raise ApiError(404, "NOT_FOUND", "Akun Unggah tidak ditemukan.")
    publisher = registry.get_publisher(account.platform, cfg)
    if publisher is not None and tokens.load_tokens(account.keyring_ref):
        try:
            publisher.revoke(tokens.store(account.keyring_ref))
        except Exception as exc:  # noqa: BLE001 - pencabutan di platform best-effort
            log.warning("cabut token gagal", platform=account.platform, error=str(exc))
    _drop_account(session, account)
    session.commit()
    return {"disconnected": True}
