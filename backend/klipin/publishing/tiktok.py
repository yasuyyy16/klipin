"""Adapter TikTok (INT-10): Content Posting API, Direct Post dengan `FILE_UPLOAD`.

Dokumentasi resmi dicek 2026-12-12. TikTok baru memposting setelah semua byte diterima, jadi
init ulang aman selama berkas belum lengkap; sesudah lengkap hanya statusnya yang dicek.
Refresh token berganti setiap dipakai: hasil refresh harus langsung tersimpan.
"""

import base64
import threading
from datetime import UTC, datetime
from time import monotonic, sleep, time
from typing import Any
from urllib.parse import urlencode

import httpx

from klipin.publishing.base import (
    Limits,
    OAuthResult,
    PublisherAuthError,
    PublisherError,
    PublisherSetupError,
    PublisherTransientError,
    PublishHooks,
    PublishRequest,
    PublishResult,
    TokenStore,
)
from klipin.publishing.http import send

AUTHORIZE_URL = "https://www.tiktok.com/v2/auth/authorize/"
BASE_URL = "https://open.tiktokapis.com/v2"
POST_SCOPE = "video.publish"
DRAFT_SCOPE = "video.upload"

CHUNK_TIMEOUT_S = 120.0
REFRESH_MARGIN_S = 300
CREATOR_TTL_S = 3600
POLL_S = 10
PUBLISH_TIMEOUT_S = 15 * 60

# Panduan TikTok: potongan 5–64 MB, berurutan, sisa byte ikut potongan terakhir.
CHUNK_BYTES = 10_000_000
MAX_BYTES = 4 * 10**9
MIN_DURATION_S = 180  # semua kreator boleh mengunggah 3 menit
DRAFT_MAX_S = 600
CAPTION_MAX = 2200  # satuan UTF-16

PRIVACY = {"public": "PUBLIC_TO_EVERYONE", "followers": "FOLLOWER_OF_CREATOR", "private": "SELF_ONLY"}
VISIBILITY = {v: k for k, v in PRIVACY.items()}

DELIVERED = ("PUBLISH_COMPLETE", "SEND_TO_USER_INBOX")
MSG_VISIBILITY = "Visibilitas ini tidak diizinkan akun TikTok kamu. Pilih visibilitas lain."
MSG_MAYBE_POSTED = ("Video sudah terkirim ke TikTok dan tetap bisa terposting. "
                    "Cek aplikasi TikTok sebelum mengunggah lagi.")
MSG_MAYBE_DRAFT = ("Video sudah terkirim ke TikTok dan tetap bisa masuk sebagai draf. "
                   "Cek Kotak masuk di aplikasi TikTok sebelum mengirim lagi.")
MESSAGES = {
    "unaudited_client_can_only_post_to_private_accounts":
        "Aplikasi TikTok kamu belum diaudit: akun harus private, atau pakai unggah manual.",
    "spam_risk_too_many_posts": "Batas posting harian TikTok tercapai. Coba lagi besok atau unggah manual.",
    "spam_risk_too_many_pending_share":
        "TikTok hanya menerima 5 draf tertunda dalam 24 jam. Posting dulu draf yang ada, atau unggah manual.",
    "spam_risk_user_banned_from_posting":
        "TikTok memblokir akun ini dari memposting. Cek notifikasi di aplikasi TikTok.",
    "reached_active_user_cap": "Kuota pengguna harian aplikasi TikTok kamu tercapai. Coba lagi besok.",
    "privacy_level_option_mismatch": MSG_VISIBILITY,
    "spam_risk_text": "TikTok menolak caption atau hashtag ini. Ubah teksnya lalu coba lagi.",
    "spam_risk": "TikTok menolak unggahan ini karena dianggap berisiko.",
    "file_format_check_failed": "Format video ditolak TikTok.",
    "duration_check_failed": "Durasi video ditolak TikTok.",
    "frame_rate_check_failed": "Frame rate video ditolak TikTok (harus 23–60 FPS).",
    "picture_size_check_failed": "Resolusi video ditolak TikTok (harus 360–4096 px).",
}
AUTH_CODES = {"access_token_invalid", "scope_not_authorized", "auth_removed", "invalid_grant"}
TRANSIENT_CODES = {"rate_limit_exceeded", "internal_error", "internal"}
UNKNOWN_PUBLISH_CODES = {"invalid_publish_id", "token_not_authorized_for_specified_publish_id"}

_refresh_lock = threading.Lock()
_creator_cache: dict[str, tuple[float, dict[str, Any]]] = {}


class _UnknownPublishId(PublisherError):
    pass


def reset_cache() -> None:
    _creator_cache.clear()


def _error(code: str, status: int = 200) -> PublisherError:
    if code in AUTH_CODES:
        return PublisherAuthError(f"TikTok: {code}")
    if code in TRANSIENT_CODES or status == 429 or status >= 500:
        return PublisherTransientError(f"TikTok HTTP {status} {code}".rstrip())
    if code in UNKNOWN_PUBLISH_CODES:
        return _UnknownPublishId(code)
    return PublisherError(MESSAGES.get(code) or f"TikTok menolak permintaan ({code or f'HTTP {status}'}).")


def _json(resp: httpx.Response) -> dict[str, Any]:
    try:
        body = resp.json()
    except ValueError:
        body = None
    if isinstance(body, dict):
        return body
    raise _error("", resp.status_code if resp.status_code >= 400 else 502)


def _data(resp: httpx.Response) -> dict[str, Any]:
    body = _json(resp)
    error = body.get("error")
    code = str(error.get("code") or "") if isinstance(error, dict) else ""
    if resp.status_code >= 400 or code not in ("", "ok"):
        raise _error(code, resp.status_code)
    return body.get("data") or {}


class TikTokPublisher:
    platform = "tiktok"

    def __init__(self, client_key: str, client_secret: str, *, audited: bool = False) -> None:
        self._credentials = {"client_key": client_key, "client_secret": client_secret}
        self.audited = audited  # tanpa audit, posting langsung hanya bisa private: kirim draf saja

    # --- OAuth & token ---------------------------------------------------------

    @property
    def _scope(self) -> str:
        return POST_SCOPE if self.audited else DRAFT_SCOPE

    def authorize_url(self, state: str, code_challenge: str, redirect_uri: str) -> str:
        # Login Kit desktop memakai SHA-256 heksadesimal, bukan base64url seperti RFC 7636.
        digest = base64.urlsafe_b64decode(code_challenge + "=" * (-len(code_challenge) % 4))
        return AUTHORIZE_URL + "?" + urlencode({
            "client_key": self._credentials["client_key"], "response_type": "code",
            "scope": f"user.info.basic,{self._scope}", "redirect_uri": redirect_uri, "state": state,
            "code_challenge": digest.hex(), "code_challenge_method": "S256"})

    def _request_token(self, **form: str) -> dict[str, Any]:
        resp = send("POST", f"{BASE_URL}/oauth/token/", data={**self._credentials, **form})
        body = _json(resp)
        if body.get("error") or resp.status_code >= 400:
            raise _error(str(body.get("error") or ""), resp.status_code)
        try:
            return {"access_token": body["access_token"], "refresh_token": body["refresh_token"],
                    "open_id": body["open_id"], "expires_at": time() + int(body["expires_in"]),
                    "refresh_expires_at": time() + int(body["refresh_expires_in"]),
                    "scope": body.get("scope") or ""}
        except (KeyError, TypeError, ValueError) as exc:
            raise PublisherError("Respons token TikTok tidak dikenali.") from exc

    def finish_oauth(self, code: str, code_verifier: str, redirect_uri: str) -> OAuthResult:
        tokens = self._request_token(code=code, grant_type="authorization_code",
                                     redirect_uri=redirect_uri, code_verifier=code_verifier)
        scopes = tokens.pop("scope").split(",")
        if self._scope not in scopes:
            raise PublisherSetupError("Akun TikTok tidak memberi izin mengirim video.", "no_permission")
        user = _data(send("GET", f"{BASE_URL}/user/info/", params={"fields": "open_id,display_name"},
                           headers={"Authorization": f"Bearer {tokens['access_token']}"})).get("user") or {}
        expires = datetime.fromtimestamp(tokens["refresh_expires_at"], UTC)
        return OAuthResult(external_account_id=tokens["open_id"],
                           display_name=user.get("display_name") or "Akun TikTok", scopes=scopes,
                           tokens=tokens, token_expires_at=expires.strftime("%Y-%m-%dT%H:%M:%SZ"))

    def _fresh_tokens(self, store: TokenStore, rejected: str | None = None) -> dict[str, Any]:
        """Token yang masih berlaku; di-refresh bila hampir habis atau baru saja ditolak TikTok."""
        with _refresh_lock:
            saved = store.load()
            if not saved or not saved.get("refresh_token"):
                raise PublisherAuthError("Token tidak ditemukan di keyring.")
            if (saved["access_token"] != rejected
                    and saved.get("expires_at", 0) - time() > REFRESH_MARGIN_S):
                return saved
            try:
                fresh = self._request_token(grant_type="refresh_token",
                                            refresh_token=saved["refresh_token"])
            except PublisherAuthError:
                # API dan Worker adalah dua proses: yang lain mungkin baru saja memakai refresh token ini.
                for _ in range(3):
                    latest = store.load()
                    if latest and latest["access_token"] != saved["access_token"]:
                        return latest
                    sleep(0.5)
                raise
            fresh.pop("scope")
            store.save(fresh)
            return fresh

    def _post(self, store: TokenStore, path: str, body: dict[str, Any]) -> dict[str, Any]:
        access = self._fresh_tokens(store)["access_token"]
        for attempt in range(2):
            resp = send("POST", BASE_URL + path, json=body, headers={
                "Authorization": f"Bearer {access}", "Content-Type": "application/json; charset=UTF-8"})
            try:
                return _data(resp)
            except PublisherAuthError as exc:
                if attempt or "access_token_invalid" not in str(exc):
                    raise
                access = self._fresh_tokens(store, rejected=access)["access_token"]
        raise AssertionError("tidak tercapai")

    def revoke(self, store: TokenStore) -> None:
        access = self._fresh_tokens(store)["access_token"]
        resp = send("POST", f"{BASE_URL}/oauth/revoke/", data={**self._credentials, "token": access})
        if resp.status_code >= 400:
            raise _error("", resp.status_code)

    # --- Batas akun --------------------------------------------------------------

    def _creator(self, store: TokenStore, *, cached: bool) -> dict[str, Any]:
        open_id = (store.load() or {}).get("open_id", "")
        hit = _creator_cache.get(open_id)
        if cached and hit and hit[0] > monotonic():
            return hit[1]
        info = self._post(store, "/post/publish/creator_info/query/", {})
        _creator_cache[open_id] = (monotonic() + CREATOR_TTL_S, info)
        return info

    def limits(self, store: TokenStore) -> Limits:
        if not self.audited:
            return Limits(DRAFT_MAX_S, MAX_BYTES, CAPTION_MAX, None, [], draft=True)
        info = self._creator(store, cached=True)
        options = [VISIBILITY[o] for o in info.get("privacy_level_options") or [] if o in VISIBILITY]
        return Limits(max_duration_s=int(info.get("max_video_post_duration_sec") or MIN_DURATION_S), max_bytes=MAX_BYTES,
                      caption_max=CAPTION_MAX, title_max=None,
                      visibility_options=options)

    # --- Posting -----------------------------------------------------------------

    def publish(self, request: PublishRequest, store: TokenStore, hooks: PublishHooks) -> PublishResult:
        publish_id, upload_url, offset = request.platform_publish_id, request.resumable_session_url, 0
        if publish_id:
            state = self._status(store, publish_id)
            if state.get("status") in DELIVERED:
                return self._result(request, store, publish_id, state)
            offset = state.get("uploaded_bytes") or 0
            unfinished = offset < request.file_bytes and not upload_url
            if state.get("status") in (None, "FAILED") or unfinished:
                publish_id = None
        if publish_id is None:
            publish_id, upload_url = (self._init if self.audited else self._init_draft)(request, store)
            hooks.save_state(platform_publish_id=publish_id, resumable_session_url=upload_url)
            offset = 0
        if offset < request.file_bytes:
            self._send_file(request, store, hooks, publish_id, str(upload_url), offset)
        return self._wait(request, store, hooks, publish_id)

    def _init(self, request: PublishRequest, store: TokenStore) -> tuple[str, str]:
        info = self._creator(store, cached=False)
        max_s = int(info.get("max_video_post_duration_sec") or MIN_DURATION_S)
        if request.duration_ms > max_s * 1000:
            raise PublisherError(f"Durasi klip melebihi batas TikTok akun ini ({max_s} detik).")
        if len(request.description.encode("utf-16-le")) // 2 > CAPTION_MAX:
            raise PublisherError(
                f"Caption, hashtag, dan template melebihi batas TikTok ({CAPTION_MAX} karakter).")
        privacy = PRIVACY.get(request.visibility or "private")
        if privacy not in (info.get("privacy_level_options") or []):
            raise PublisherError(MSG_VISIBILITY)
        return self._open_upload(request, store, "/post/publish/video/init/", {
            "post_info": {
                "title": request.description, "privacy_level": privacy,
                "disable_comment": bool(info.get("comment_disabled")),
                "disable_duet": bool(info.get("duet_disabled")),
                "disable_stitch": bool(info.get("stitch_disabled")),
                "brand_content_toggle": False, "brand_organic_toggle": False}})

    def _init_draft(self, request: PublishRequest, store: TokenStore) -> tuple[str, str]:
        if request.duration_ms > DRAFT_MAX_S * 1000:
            raise PublisherError(f"Durasi klip melebihi batas draf TikTok ({DRAFT_MAX_S} detik).")
        return self._open_upload(request, store, "/post/publish/inbox/video/init/", {})

    def _open_upload(self, request: PublishRequest, store: TokenStore, path: str,
                     body: dict[str, Any]) -> tuple[str, str]:
        chunk, count = self._chunks(request.file_bytes)
        data = self._post(store, path, {**body, "source_info": {
            "source": "FILE_UPLOAD", "video_size": request.file_bytes,
            "chunk_size": chunk, "total_chunk_count": count}})
        try:
            return data["publish_id"], data["upload_url"]
        except KeyError as exc:
            raise PublisherError("Respons TikTok tidak dikenali.") from exc

    @staticmethod
    def _chunks(size: int) -> tuple[int, int]:
        count = size // CHUNK_BYTES
        return (CHUNK_BYTES, count) if count > 1 else (size, 1)

    def _send_file(self, request: PublishRequest, store: TokenStore, hooks: PublishHooks,
                   publish_id: str, upload_url: str, offset: int) -> None:
        total = request.file_bytes
        chunk, count = self._chunks(total)
        try:
            with open(request.file_path, "rb") as file:
                for index in range(offset // chunk, count):
                    start = index * chunk
                    end = total if index == count - 1 else start + chunk
                    hooks.progress(round(start * 80 / total), "Mengunggah ke TikTok")
                    file.seek(start)
                    resp = send("PUT", upload_url, timeout=CHUNK_TIMEOUT_S, content=file.read(end - start),
                                 headers={"Content-Type": "video/mp4",
                                          "Content-Range": f"bytes {start}-{end - 1}/{total}"})
                    if resp.status_code in (403, 404, 416):
                        state = self._status(store, publish_id)
                        if (state.get("status") in DELIVERED
                                or (state.get("uploaded_bytes") or 0) >= total):
                            return
                        hooks.save_state(platform_publish_id=None, resumable_session_url=None)
                        raise PublisherTransientError(f"sesi unggah ditolak: HTTP {resp.status_code}")
                    if resp.status_code >= 400:
                        raise _error("", resp.status_code)
        except OSError as exc:
            raise PublisherError("File hasil render tidak bisa dibaca. Render ulang klip.") from exc

    def _status(self, store: TokenStore, publish_id: str) -> dict[str, Any]:
        """Status publikasi; kosong bila `publish_id` tidak dikenal untuk akun ini."""
        try:
            return self._post(store, "/post/publish/status/fetch/", {"publish_id": publish_id})
        except _UnknownPublishId:
            return {}

    def _wait(self, request: PublishRequest, store: TokenStore, hooks: PublishHooks,
              publish_id: str) -> PublishResult:
        deadline = monotonic() + PUBLISH_TIMEOUT_S
        while True:
            try:
                state = self._status(store, publish_id)
            except PublisherTransientError:
                state = {}
            if state.get("status") in DELIVERED:
                return self._result(request, store, publish_id, state)
            if state.get("status") == "FAILED":
                hooks.save_state(platform_publish_id=None, resumable_session_url=None)
                raise _error(str(state.get("fail_reason") or ""))
            if hooks.should_cancel() or monotonic() > deadline:
                raise PublisherError(MSG_MAYBE_POSTED if self.audited else MSG_MAYBE_DRAFT)
            hooks.progress(90, "TikTok memproses video")
            sleep(POLL_S)

    def _result(self, request: PublishRequest, store: TokenStore, publish_id: str,
                state: dict[str, Any]) -> PublishResult:
        # Salah ketik "publicaly" memang nama field di API TikTok. ID hanya ada untuk postingan
        # publik yang lolos moderasi; selain itu publish_id yang dicatat.
        post_id = next(iter(state.get("publicaly_available_post_id") or []), None)
        url = None
        if post_id:
            try:
                username = self._creator(store, cached=True).get("creator_username")
            except PublisherError:  # sudah terposting: jangan gagal hanya karena tautan
                username = None
            url = f"https://www.tiktok.com/@{username}/video/{post_id}" if username else None
        return PublishResult(external_post_id=str(post_id or publish_id), external_url=url,
                             posted_as_private=self.audited and request.visibility is None,
                             draft=state.get("status") == "SEND_TO_USER_INBOX")
