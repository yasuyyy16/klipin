"""Facebook Login dan Graph API, dasar adapter Instagram (INT-11) dan Facebook (INT-12).

Dokumentasi resmi dicek 2026-12-12. Token Halaman yang diambil dengan token pengguna berumur panjang
tidak punya tanggal kedaluwarsa, jadi tidak ada refresh.
"""

from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

from klipin.publishing.base import (
    PublisherAuthError,
    PublisherError,
    PublisherSetupError,
    PublisherTransientError,
    PublishHooks,
    PublishRequest,
)
from klipin.publishing.http import send

VERSION = "v27.0"
GRAPH_URL = f"https://graph.facebook.com/{VERSION}"
DIALOG_URL = f"https://www.facebook.com/{VERSION}/dialog/oauth"

UPLOAD_TIMEOUT_S = 120.0
READ_BYTES = 4 * 1024 * 1024
CLEARED = {"platform_publish_id": None, "resumable_session_url": None}

AUTH_CODES = {102, 190}
# -2, -1, 24, 9007: media Instagram belum siap atau gagal dibuat di sisi Meta.
TRANSIENT_CODES = {-2, -1, 24, 9007, 1, 2, 4, 17, 32, 341, 613, 80001, 80002}
UNKNOWN_OBJECT = (100, 33)
MSG_PERMISSION = ("Meta menolak izin posting untuk akun ini. Hubungkan ulang di Pengaturan, dan selesaikan "
                  "Page Publishing Authorization di Facebook bila diminta.")
MSG_BLOCKED = "Meta membatasi aktivitas akun ini sementara. Coba lagi nanti atau unggah manual."


class UnknownObjectError(PublisherError):
    """ID tidak ada atau tidak bisa dibaca token ini."""


@dataclass(frozen=True)
class Login:
    user_id: str
    name: str
    scopes: list[str]
    user_token: str


def transferred_bytes(phase: dict[str, Any], total: int) -> int:
    """Byte yang sudah diterima Meta. Ejaan field dan status berbeda antara dokumentasi IG dan Halaman."""
    if phase.get("status") in ("complete", "completed"):
        return total
    return int(phase.get("bytes_transferred") or phase.get("bytes_transfered") or 0)


def graph_error(resp: httpx.Response, label: str, subcodes: dict[int, str]) -> PublisherError | None:
    """`None` bila respons sukses. Pesan mentah Meta tidak dipakai karena bisa memuat token."""
    try:
        body = resp.json()
    except ValueError:
        body = None
    error = body.get("error") if isinstance(body, dict) else None
    if not isinstance(error, dict):
        if resp.status_code < 400 and body is not None:
            return None
        if 400 <= resp.status_code < 500 and resp.status_code != 429:
            return PublisherError(f"{label} menolak permintaan (HTTP {resp.status_code}).")
        return PublisherTransientError(f"{label} HTTP {resp.status_code}")
    code, subcode = error.get("code"), error.get("error_subcode")
    detail = f"{code}/{subcode}" if subcode else str(code)
    for number in (subcode, code):
        if number in subcodes:
            return PublisherError(subcodes[number])
    if code in AUTH_CODES:
        return PublisherAuthError(f"{label}: {detail}")
    if (code, subcode) == UNKNOWN_OBJECT:
        return UnknownObjectError(f"{label} menolak permintaan ({detail}).")
    if error.get("is_transient") or code in TRANSIENT_CODES or resp.status_code >= 500:
        return PublisherTransientError(f"{label}: {detail}")
    if code == 368:
        return PublisherError(MSG_BLOCKED)
    if code == 10 or isinstance(code, int) and 200 <= code <= 299:
        return PublisherError(MSG_PERMISSION)
    return PublisherError(f"{label} menolak permintaan: {error['error_user_msg']}"
                          if error.get("error_user_msg") else f"{label} menolak permintaan ({detail}).")


class MetaGraph:
    def __init__(self, app_id: str, app_secret: str, label: str,
                 subcodes: dict[int, str] | None = None) -> None:
        self._app_id = app_id
        self._app_secret = app_secret
        self._label = label
        self._subcodes = subcodes or {}

    def check(self, resp: httpx.Response) -> Any:
        error = graph_error(resp, self._label, self._subcodes)
        if error is not None:
            raise error
        return resp.json()

    def call(self, method: str, path: str, token: str, **kwargs: Any) -> Any:
        return self.check(send(method, f"{GRAPH_URL}/{path}",
                               headers={"Authorization": f"OAuth {token}"}, **kwargs))

    def authorize_url(self, state: str, redirect_uri: str, scopes: tuple[str, ...]) -> str:
        # `rerequest`: izin yang pernah ditolak ditanyakan lagi saat Hubungkan diulang.
        return DIALOG_URL + "?" + urlencode({
            "client_id": self._app_id, "redirect_uri": redirect_uri, "state": state,
            "response_type": "code", "scope": ",".join(scopes), "auth_type": "rerequest"})

    def _access_token(self, **params: str) -> str:
        body = self.check(send("GET", f"{GRAPH_URL}/oauth/access_token", params={
            "client_id": self._app_id, "client_secret": self._app_secret, **params}))
        token = body.get("access_token")
        if not token:
            raise PublisherError("Respons token Meta tidak dikenali.")
        return str(token)

    def login(self, code: str, redirect_uri: str, required_scope: str) -> Login:
        short = self._access_token(code=code, redirect_uri=redirect_uri)
        token = self._access_token(grant_type="fb_exchange_token", fb_exchange_token=short)
        granted = [p["permission"] for p in self.call("GET", "me/permissions", token).get("data") or []
                   if p.get("status") == "granted"]
        if required_scope not in granted:
            raise PublisherSetupError(f"Akun {self._label} tidak memberi izin memposting.", "no_permission")
        me = self.call("GET", "me", token, params={"fields": "id,name"})
        return Login(user_id=str(me["id"]), name=me.get("name") or "Akun Meta", scopes=granted,
                     user_token=token)

    def pages(self, user_token: str, fields: str) -> list[dict[str, Any]]:
        # shortcut: 100 Halaman pertama, tambahkan paginasi bila ada pengguna dengan lebih banyak Halaman.
        return self.call("GET", "me/accounts", user_token,
                         params={"fields": fields, "limit": "100"}).get("data") or []

    def revoke(self, user_id: str, permissions: tuple[str, ...]) -> None:
        for permission in permissions:
            self.call("DELETE", f"{user_id}/permissions/{permission}", f"{self._app_id}|{self._app_secret}")

    def upload(self, request: PublishRequest, token: str, hooks: PublishHooks, upload_url: str,
               offset: int) -> None:
        """Kirim sisa berkas ke `rupload.facebook.com` dalam satu permintaan streaming."""
        total = request.file_bytes

        def chunks() -> Iterator[bytes]:
            sent = offset
            with open(request.file_path, "rb") as file:
                file.seek(offset)
                while data := file.read(READ_BYTES):
                    hooks.progress(round(sent * 80 / total), f"Mengunggah ke {self._label}")
                    yield data
                    sent += len(data)

        try:
            resp = send("POST", upload_url, timeout=UPLOAD_TIMEOUT_S, content=chunks(), headers={
                "Authorization": f"OAuth {token}", "offset": str(offset), "file_size": str(total),
                "Content-Length": str(total - offset)})
        except OSError as exc:
            raise PublisherError("File hasil render tidak bisa dibaca. Render ulang klip.") from exc
        try:
            body = resp.json()
        except ValueError:
            body = {}
        if resp.status_code < 400 and body.get("success"):
            return
        debug = body.get("debug_info") or {}
        if not debug:
            self.check(resp)
        if debug.get("retriable", True) or resp.status_code >= 500:
            raise PublisherTransientError(f"unggah ditolak: HTTP {resp.status_code} {debug.get('type', '')}")
        hooks.save_state(**CLEARED)
        if offset:  # sesi lama tidak bisa dilanjutkan: mulai dari awal di percobaan berikutnya
            raise PublisherTransientError(f"lanjutan unggah ditolak: {debug.get('type')}")
        raise PublisherError(f"{self._label} menolak video ini ({debug.get('type')}).")
