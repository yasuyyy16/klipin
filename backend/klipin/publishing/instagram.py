"""Adapter Instagram Reels (INT-11): container → unggah file lokal → tunggu `FINISHED` → `media_publish`.

Reel baru tayang saat `media_publish` dipanggil, jadi membuat container ulang selalu aman kecuali
statusnya sudah `PUBLISHED`.
"""

import re
from collections.abc import Iterator
from time import monotonic, sleep
from typing import Any

from klipin.publishing.base import (
    Limits,
    OAuthResult,
    OAuthTarget,
    PublisherAuthError,
    PublisherError,
    PublisherTransientError,
    PublishHooks,
    PublishRequest,
    PublishResult,
    TokenStore,
)
from klipin.publishing.http import send
from klipin.publishing.meta import MetaGraph, UnknownObjectError

PUBLISH_SCOPE = "instagram_content_publish"
SCOPES = ("instagram_basic", PUBLISH_SCOPE, "pages_show_list", "pages_read_engagement")
OWN_SCOPES = (PUBLISH_SCOPE, "instagram_basic")  # izin Halaman dipakai bersama adapter Facebook

LIMITS = Limits(max_duration_s=900, max_bytes=300_000_000, caption_max=2200, title_max=None,
                visibility_options=[])
MAX_HASHTAGS = 30
MAX_MENTIONS = 20
UPLOAD_TIMEOUT_S = 120.0
READ_BYTES = 4 * 1024 * 1024
POLL_S = 10
PUBLISH_TIMEOUT_S = 15 * 60

SUBCODES = {
    2207042: "Batas posting harian Instagram tercapai. Coba lagi besok atau unggah manual.",
    2207051: "Instagram membatasi aktivitas akun ini sementara. Coba lagi nanti atau unggah manual.",
    2207050: "Akun Instagram ini sedang dibatasi. Buka aplikasi Instagram untuk menyelesaikannya.",
    2207026: "Format video ditolak Instagram.",
    2207010: "Caption terlalu panjang untuk Instagram.",
    2207040: "Caption Instagram maksimal 20 sebutan (@).",
}
CLEARED = {"platform_publish_id": None, "resumable_session_url": None}


class InstagramPublisher:
    platform = "instagram"

    def __init__(self, app_id: str, app_secret: str) -> None:
        self._graph = MetaGraph(app_id, app_secret, "Instagram", SUBCODES)

    def authorize_url(self, state: str, code_challenge: str, redirect_uri: str) -> str:
        return self._graph.authorize_url(state, redirect_uri, SCOPES)

    def finish_oauth(self, code: str, code_verifier: str, redirect_uri: str) -> OAuthResult:
        login = self._graph.login(code, redirect_uri, PUBLISH_SCOPE)
        targets = []
        for page in self._graph.pages(login.user_token,
                                      "name,access_token,instagram_business_account{id,username}"):
            account = page.get("instagram_business_account")
            if account and page.get("access_token"):
                targets.append(OAuthTarget(str(account["id"]), account.get("username") or page["name"],
                                           {"access_token": page["access_token"]}))
        return OAuthResult(external_account_id=login.user_id, display_name=login.name, scopes=login.scopes,
                           tokens={"user_id": login.user_id}, targets=targets)

    def limits(self, store: TokenStore) -> Limits:
        return LIMITS

    def revoke(self, store: TokenStore) -> None:
        self._graph.revoke((store.load() or {})["user_id"], OWN_SCOPES)

    def publish(self, request: PublishRequest, store: TokenStore, hooks: PublishHooks) -> PublishResult:
        token = (store.load() or {}).get("access_token")
        if not token:
            raise PublisherAuthError("Token tidak ditemukan di keyring.")
        container, upload_url, offset = request.platform_publish_id, request.resumable_session_url, 0
        if container:
            state = self._status(container, token)
            if state.get("status_code") == "PUBLISHED":  # respons media_publish sempat hilang
                return PublishResult(container, None, posted_as_private=False)
            phase = (state.get("video_status") or {}).get("uploading_phase") or {}
            offset = int(phase.get("bytes_transferred") or 0)
            uploaded = (state.get("status_code") == "FINISHED" or phase.get("status") == "complete"
                        or offset >= request.file_bytes)
            if uploaded and state.get("status_code") in ("FINISHED", "IN_PROGRESS"):
                offset = request.file_bytes
            elif state.get("status_code") != "IN_PROGRESS" or not upload_url:
                container = None
        if container is None:
            container, upload_url = self._create(request, token)
            hooks.save_state(platform_publish_id=container, resumable_session_url=upload_url)
            offset = 0
        if offset < request.file_bytes:
            self._send_file(request, token, hooks, str(upload_url), offset)
        self._wait(container, token, hooks)
        hooks.progress(95, "Menerbitkan Reel")
        media_id = str(self._graph.call("POST", f"{request.target_id}/media_publish", token,
                                        data={"creation_id": container})["id"])
        return PublishResult(media_id, self._permalink(media_id, token), posted_as_private=False)

    def _create(self, request: PublishRequest, token: str) -> tuple[str, str]:
        text = request.description
        if len(text) > LIMITS.caption_max:
            raise PublisherError("Caption, hashtag, dan template melebihi batas Instagram (2200 karakter).")
        if len(re.findall(r"#\w+", text)) > MAX_HASHTAGS:
            raise PublisherError("Instagram menerima maksimal 30 hashtag, termasuk yang ada di caption.")
        if len(re.findall(r"@\w+", text)) > MAX_MENTIONS:
            raise PublisherError("Instagram menerima maksimal 20 sebutan (@) di caption.")
        body = self._graph.call("POST", f"{request.target_id}/media", token, data={
            "media_type": "REELS", "upload_type": "resumable", "caption": text})
        try:
            return str(body["id"]), body["uri"]
        except KeyError as exc:
            raise PublisherError("Respons Instagram tidak dikenali.") from exc

    def _send_file(self, request: PublishRequest, token: str, hooks: PublishHooks,
                   upload_url: str, offset: int) -> None:
        total = request.file_bytes

        def chunks() -> Iterator[bytes]:
            sent = offset
            with open(request.file_path, "rb") as file:
                file.seek(offset)
                while data := file.read(READ_BYTES):
                    hooks.progress(round(sent * 80 / total), "Mengunggah ke Instagram")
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
            self._graph.check(resp)
        if debug.get("retriable") or resp.status_code >= 500 or not debug:
            raise PublisherTransientError(f"unggah ditolak: HTTP {resp.status_code} {debug.get('type', '')}")
        hooks.save_state(**CLEARED)
        if offset:  # sesi lama tidak bisa dilanjutkan: mulai dari awal di percobaan berikutnya
            raise PublisherTransientError(f"lanjutan unggah ditolak: {debug.get('type')}")
        raise PublisherError(f"Instagram menolak video ini ({debug.get('type')}).")

    def _status(self, container: str, token: str) -> dict[str, Any]:
        """Status container; kosong bila sudah tidak ada."""
        try:
            return self._graph.call("GET", container, token,
                                    params={"fields": "status_code,status,video_status"})
        except UnknownObjectError:
            return {}

    def _wait(self, container: str, token: str, hooks: PublishHooks) -> None:
        deadline = monotonic() + PUBLISH_TIMEOUT_S
        while True:
            try:
                state = self._status(container, token)
            except PublisherTransientError:
                state = {}
            code = state.get("status_code")
            if code == "FINISHED":
                return
            if code in ("ERROR", "EXPIRED"):
                hooks.save_state(**CLEARED)
                found = re.search(r"\b2207\d{3}\b", str(state.get("status") or ""))
                subcode = int(found.group()) if found else None
                raise PublisherError(SUBCODES.get(subcode or 0)
                                     or f"Instagram gagal memproses video ({subcode or code}).")
            if monotonic() > deadline:
                raise PublisherError("Instagram belum selesai memproses video setelah 15 menit. "
                                     "Belum ada yang diposting, coba lagi nanti.")
            hooks.progress(85, "Instagram memproses video")
            sleep(POLL_S)

    def _permalink(self, media_id: str, token: str) -> str | None:
        try:  # sudah terposting: jangan gagal hanya karena tautan
            return self._graph.call("GET", media_id, token, params={"fields": "permalink"}).get("permalink")
        except PublisherError:
            return None
