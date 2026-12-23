"""Adapter YouTube (INT-07): `videos.insert` dengan protokol unggah resumable, tanpa pustaka klien Google.

Dokumentasi resmi dicek 2026-12-12. Video baru dibuat setelah byte terakhir diterima; sesi yang sudah
selesai mengembalikan respons sukses aslinya saat ditanya, jadi sesi lama selalu ditanya dulu.
"""

import threading
from datetime import UTC, datetime, timedelta
from time import monotonic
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
from klipin.publishing.http import API_TIMEOUT_S, send

AUTHORIZE_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
API_URL = "https://www.googleapis.com/youtube/v3"
INSERT_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
SCOPES = ("https://www.googleapis.com/auth/youtube.upload",
          "https://www.googleapis.com/auth/youtube.readonly")

# 180 dtk = batas Shorts. Sejak 2 November 2026 project yang belum diaudit tidak lagi dikunci private.
LIMITS = Limits(max_duration_s=180, max_bytes=256 * 1024**3, caption_max=5000, title_max=100,
                visibility_options=["private", "unlisted", "public"])
CHUNK_BYTES = 2 * 1024 * 1024  # kelipatan 256 KB; kecil agar progres dan pembatalan cepat terasa
CHUNK_TIMEOUT_S = 120.0
REFRESH_MARGIN_S = 300
CATEGORIES = {"gaming": "20", "faceless": "27"}  # 27 = Education
DEFAULT_CATEGORY = "22"  # People & Blogs
SESSION_GONE = (404, 410)

NO_CHANNEL = "youtubeSignupRequired"
MESSAGES = {
    "quotaExceeded": "Kuota unggah harian habis, coba besok.",
    "dailyLimitExceeded": "Kuota unggah harian habis, coba besok.",
    "uploadLimitExceeded": "Batas unggah harian kanal YouTube tercapai. Coba lagi besok atau unggah manual.",
    NO_CHANNEL: "Akun Google ini belum punya kanal YouTube.",
    "authenticatedUserAccountSuspended": "Akun YouTube ini sedang ditangguhkan.",
    "channelSuspended": "Kanal YouTube ini sedang ditangguhkan.",
    "invalidTitle": "Judul ditolak YouTube.",
    "invalidDescription": "Deskripsi ditolak YouTube.",
    "forbiddenPrivacySetting": "Visibilitas ini ditolak YouTube. Pilih visibilitas lain.",
}
AUTH_REASONS = {"authError", "insufficientPermissions", "invalid_grant"}
TRANSIENT_REASONS = {"rateLimitExceeded", "userRateLimitExceeded", "backendError", "internalError"}

_lock = threading.Lock()
_access_cache: dict[str, tuple[float, str]] = {}  # refresh token → (habis, access token)


class _NoChannel(PublisherError):
    pass


def reset_cache() -> None:
    _access_cache.clear()


def _error(resp: httpx.Response) -> PublisherError:
    """Bentuk API (`error.errors[].reason`) dan OAuth (`error` berupa teks). Pesan mentah tidak dipakai."""
    try:
        error = resp.json().get("error")
    except (ValueError, AttributeError):
        error = None
    if isinstance(error, dict):
        reason = str(((error.get("errors") or [{}])[0]).get("reason") or error.get("status") or "")
    else:
        reason = str(error or "")
    if reason == NO_CHANNEL:
        return _NoChannel(MESSAGES[reason])
    if reason == "accessNotConfigured":
        return PublisherSetupError("YouTube Data API v3 belum diaktifkan di project Google Cloud kamu.",
                                   "api_disabled")
    if reason == "invalid_client":
        return PublisherSetupError("Client ID atau client secret ditolak Google. Hubungkan ulang akun ini di "
                                   "Pengaturan.", "invalid_client")
    if reason in MESSAGES:
        return PublisherError(MESSAGES[reason])
    if reason in AUTH_REASONS or resp.status_code == 401:
        return PublisherAuthError(f"YouTube: {reason or 'HTTP 401'}")
    if reason in TRANSIENT_REASONS or resp.status_code == 429 or resp.status_code >= 500:
        return PublisherTransientError(f"YouTube HTTP {resp.status_code} {reason}".rstrip())
    return PublisherError(f"YouTube menolak permintaan ({reason or f'HTTP {resp.status_code}'}).")


def _next_byte(resp: httpx.Response) -> int:
    """Byte berikutnya menurut `Range: bytes=0-N` pada 308; tanpa header berarti belum ada yang tersimpan."""
    stored = resp.headers.get("Range")
    return int(stored.rsplit("-", 1)[1]) + 1 if stored else 0


class YouTubePublisher:
    platform = "youtube"

    def __init__(self, client_id: str, client_secret: str) -> None:
        self._client = {"client_id": client_id, "client_secret": client_secret}

    # --- OAuth & token ---------------------------------------------------------

    def authorize_url(self, state: str, code_challenge: str, redirect_uri: str) -> str:
        return AUTHORIZE_URL + "?" + urlencode({
            "client_id": self._client["client_id"], "redirect_uri": redirect_uri, "response_type": "code",
            "scope": " ".join(SCOPES), "state": state, "code_challenge": code_challenge,
            "code_challenge_method": "S256", "access_type": "offline", "prompt": "consent select_account"})

    def _token(self, **form: str) -> dict[str, Any]:
        resp = send("POST", TOKEN_URL, data={**self._client, **form})
        if resp.status_code >= 400:
            raise _error(resp)
        body = resp.json()
        if not body.get("access_token"):
            raise PublisherError("Respons token Google tidak dikenali.")
        return body

    def finish_oauth(self, code: str, code_verifier: str, redirect_uri: str) -> OAuthResult:
        body = self._token(code=code, code_verifier=code_verifier, grant_type="authorization_code",
                           redirect_uri=redirect_uri)
        scopes = str(body.get("scope") or "").split()
        if not set(SCOPES) <= set(scopes) or not body.get("refresh_token"):
            raise PublisherSetupError("Akun Google tidak memberi semua izin mengunggah ke YouTube.",
                                      "no_permission")
        resp = send("GET", f"{API_URL}/channels", params={"part": "snippet", "mine": "true"},
                    headers={"Authorization": f"Bearer {body['access_token']}"})
        error = _error(resp) if resp.status_code >= 400 else None
        if error is not None and not isinstance(error, _NoChannel):
            raise error
        channels = [] if error else resp.json().get("items") or []
        # Hanya refresh token yang disimpan: access token Google boleh sampai 2048 byte, sedangkan satu
        # entri Windows Credential Manager maksimal 2560 byte UTF-16.
        result = OAuthResult(external_account_id="", display_name="", scopes=scopes,
                             tokens={"refresh_token": body["refresh_token"]})
        if not channels:
            result.targets = []
            return result
        result.external_account_id = channels[0]["id"]
        result.display_name = channels[0]["snippet"]["title"]
        if body.get("refresh_token_expires_in"):
            expires = datetime.now(UTC) + timedelta(seconds=int(body["refresh_token_expires_in"]))
            result.token_expires_at = expires.strftime("%Y-%m-%dT%H:%M:%SZ")
        return result

    def _access(self, store: TokenStore, rejected: str | None = None) -> str:
        with _lock:
            saved = store.load() or {}
            refresh = saved.get("refresh_token")
            if not refresh:
                raise PublisherAuthError("Token tidak ditemukan di keyring.")
            expires, access = _access_cache.get(refresh, (0.0, ""))
            if access and access != rejected and expires > monotonic():
                return access
            # Refresh token hanya berlaku untuk client yang menerbitkannya (K-112).
            own = {k: saved[k] for k in self._client if k in saved}
            body = self._token(**own, grant_type="refresh_token", refresh_token=refresh)
            if body.get("refresh_token") and body["refresh_token"] != refresh:
                refresh = body["refresh_token"]
                store.save({**saved, "refresh_token": refresh})
            lifetime = int(body.get("expires_in") or 0) - REFRESH_MARGIN_S
            _access_cache[refresh] = (monotonic() + lifetime, body["access_token"])
            return body["access_token"]

    def _call(self, store: TokenStore, method: str, url: str, *, headers: dict[str, str],
              allow: tuple[int, ...] = (), timeout: float = API_TIMEOUT_S, **kwargs: Any) -> httpx.Response:
        access = self._access(store)
        for attempt in range(2):
            resp = send(method, url, timeout=timeout,
                        headers={**headers, "Authorization": f"Bearer {access}"}, **kwargs)
            if resp.status_code < 400 or resp.status_code in allow:
                return resp
            error = _error(resp)
            if attempt or resp.status_code != 401 or not isinstance(error, PublisherAuthError):
                raise error
            access = self._access(store, rejected=access)
        raise AssertionError("tidak tercapai")

    def revoke(self, store: TokenStore) -> None:
        resp = send("POST", REVOKE_URL, data={"token": (store.load() or {})["refresh_token"]})
        if resp.status_code >= 400:
            raise _error(resp)

    def limits(self, store: TokenStore) -> Limits:
        return LIMITS

    # --- Posting -----------------------------------------------------------------

    def publish(self, request: PublishRequest, store: TokenStore, hooks: PublishHooks) -> PublishResult:
        session, offset, total = request.resumable_session_url, 0, request.file_bytes
        if session:
            resp = self._call(store, "PUT", session, allow=SESSION_GONE,
                              headers={"Content-Length": "0", "Content-Range": f"bytes */{total}"})
            if resp.status_code in (200, 201):  # respons sukses sempat hilang
                return self._result(request, resp)
            if resp.status_code in SESSION_GONE:
                session = None
            else:
                offset = _next_byte(resp)
        if not session:
            session = self._start(request, store)
            hooks.save_state(resumable_session_url=session)
        try:
            with open(request.file_path, "rb") as file:
                while True:
                    hooks.progress(round(offset * 95 / total), "Mengunggah ke YouTube")
                    end = min(offset + CHUNK_BYTES, total)
                    file.seek(offset)
                    resp = self._call(store, "PUT", session, allow=SESSION_GONE, timeout=CHUNK_TIMEOUT_S,
                                      content=file.read(end - offset),
                                      headers={"Content-Type": "video/mp4",
                                               "Content-Range": f"bytes {offset}-{end - 1}/{total}"})
                    if resp.status_code in (200, 201):
                        return self._result(request, resp)
                    if resp.status_code in SESSION_GONE:
                        hooks.save_state(resumable_session_url=None)
                        raise PublisherTransientError("sesi unggah kedaluwarsa")
                    stored = _next_byte(resp)
                    if not offset < stored < total:
                        raise PublisherTransientError(f"unggah tidak maju dari byte {offset}")
                    offset = stored
        except OSError as exc:
            raise PublisherError("File hasil render tidak bisa dibaca. Render ulang klip.") from exc

    def _start(self, request: PublishRequest, store: TokenStore) -> str:
        text = request.description
        if len(text) > LIMITS.caption_max:
            raise PublisherError("Caption, hashtag, dan template melebihi batas YouTube (5000 karakter).")
        if "<" in text or ">" in text:
            raise PublisherError("Deskripsi YouTube tidak boleh memuat tanda < atau >.")
        resp = self._call(
            store, "POST", INSERT_URL, params={"uploadType": "resumable", "part": "snippet,status"},
            headers={"X-Upload-Content-Length": str(request.file_bytes),
                     "X-Upload-Content-Type": "video/mp4"},
            json={"snippet": {"title": request.title, "description": text,
                              "categoryId": CATEGORIES.get(request.layout_preset or "", DEFAULT_CATEGORY)},
                  "status": {"privacyStatus": request.visibility or "private",
                             "selfDeclaredMadeForKids": False}})
        session = resp.headers.get("Location")
        if not session:
            raise PublisherError("Respons YouTube tidak dikenali.")
        return session

    @staticmethod
    def _result(request: PublishRequest, resp: httpx.Response) -> PublishResult:
        body = resp.json()
        privacy = (body.get("status") or {}).get("privacyStatus")
        forced = privacy == "private" and (request.visibility or "private") != "private"
        return PublishResult(body["id"], f"https://youtu.be/{body['id']}", posted_as_private=forced)
