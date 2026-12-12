"""Adapter Facebook Reels ke Halaman (INT-12): start → unggah file lokal → finish → tunggu terbit.

Satu `video_id` hanya bisa menjadi satu Reel, jadi sesi baru hanya dibuat bila sesi lama gagal,
kedaluwarsa, tidak dikenal, atau berkasnya belum lengkap dan tidak bisa dilanjutkan.
"""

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
from klipin.publishing.meta import CLEARED, MetaGraph, UnknownObjectError, transferred_bytes

PUBLISH_SCOPE = "pages_manage_posts"
SCOPES = ("pages_show_list", "pages_read_engagement", PUBLISH_SCOPE)

# Meta tidak menyebut batas ukuran berkas dan panjang deskripsi; 1 GB dan 2000 adalah batas Klipin.
LIMITS = Limits(max_duration_s=90, max_bytes=10**9, caption_max=2000, title_max=None, visibility_options=[])
POLL_S = 10
PUBLISH_TIMEOUT_S = 15 * 60

MSG_MAYBE_POSTED = ("Reel sudah dikirim ke Facebook dan tetap bisa terbit. "
                    "Cek Halaman Facebook sebelum mengunggah lagi.")
SUBCODES = {
    1363040: "Rasio video ditolak Facebook (harus antara 16:9 dan 9:16).",
    1363127: "Resolusi video ditolak Facebook (minimal 540x960).",
    1363128: "Durasi video ditolak Facebook (harus 3 sampai 90 detik).",
    1363129: "Frame rate video ditolak Facebook (harus 24 sampai 60 FPS).",
}
DEAD = {"error", "expired", "upload_failed"}


def _phase(state: dict[str, Any], name: str) -> dict[str, Any]:
    return state.get(f"{name}_phase") or {}


def _published(state: dict[str, Any]) -> bool:
    phase = _phase(state, "publishing")
    return phase.get("status") in ("complete", "completed") or phase.get("publish_status") == "published"


def _failed(state: dict[str, Any]) -> bool:
    return (state.get("video_status") in DEAD or _phase(state, "publishing").get("publish_status") == "error"
            or any(_phase(state, p).get("status") == "error" for p in ("uploading", "processing", "publishing")))


def _can_post(page: dict[str, Any]) -> bool:
    tasks = page.get("tasks") or ["CREATE_CONTENT"]  # tidak disebut: biarkan Meta yang memutuskan
    return bool(page.get("access_token")) and any("CREATE_CONTENT" in t or "FULL_CONTROL" in t for t in tasks)


class FacebookPublisher:
    platform = "facebook"

    def __init__(self, app_id: str, app_secret: str) -> None:
        self._graph = MetaGraph(app_id, app_secret, "Facebook", SUBCODES)

    def authorize_url(self, state: str, code_challenge: str, redirect_uri: str) -> str:
        return self._graph.authorize_url(state, redirect_uri, SCOPES)

    def finish_oauth(self, code: str, code_verifier: str, redirect_uri: str) -> OAuthResult:
        login = self._graph.login(code, redirect_uri, PUBLISH_SCOPE)
        targets = [OAuthTarget(str(page["id"]), page["name"], {"access_token": page["access_token"]})
                   for page in self._graph.pages(login.user_token, "id,name,access_token,tasks")
                   if _can_post(page)]
        return OAuthResult(external_account_id=login.user_id, display_name=login.name, scopes=login.scopes,
                           tokens={"user_id": login.user_id}, targets=targets)

    def limits(self, store: TokenStore) -> Limits:
        return LIMITS

    def revoke(self, store: TokenStore) -> None:
        # Izin baca Halaman dipakai bersama adapter Instagram.
        self._graph.revoke((store.load() or {})["user_id"], (PUBLISH_SCOPE,))

    def publish(self, request: PublishRequest, store: TokenStore, hooks: PublishHooks) -> PublishResult:
        token = (store.load() or {}).get("access_token")
        if not token:
            raise PublisherAuthError("Token tidak ditemukan di keyring.")
        video_id, upload_url, offset = request.platform_publish_id, request.resumable_session_url, 0
        if video_id:
            state = self._status(video_id, token)
            if not _failed(state) and (_published(state)
                                       or _phase(state, "publishing").get("status") == "in_progress"):
                return self._wait(video_id, token, hooks)  # respons finish sempat hilang
            offset = transferred_bytes(_phase(state, "uploading"), request.file_bytes)
            if not state or _failed(state) or (offset < request.file_bytes and not upload_url):
                video_id = None
        if video_id is None:
            video_id, upload_url = self._start(request, token)
            hooks.save_state(platform_publish_id=video_id, resumable_session_url=upload_url)
            offset = 0
        if offset < request.file_bytes:
            self._graph.upload(request, token, hooks, str(upload_url), offset)
        hooks.progress(85, "Menerbitkan Reel")
        self._graph.call("POST", f"{request.target_id}/video_reels", token, data={
            "upload_phase": "finish", "video_id": video_id, "video_state": "PUBLISHED",
            "description": request.description})
        return self._wait(video_id, token, hooks)

    def _start(self, request: PublishRequest, token: str) -> tuple[str, str]:
        body = self._graph.call("POST", f"{request.target_id}/video_reels", token,
                                data={"upload_phase": "start"})
        try:
            return str(body["video_id"]), body["upload_url"]
        except KeyError as exc:
            raise PublisherError("Respons Facebook tidak dikenali.") from exc

    def _status(self, video_id: str, token: str) -> dict[str, Any]:
        """Status video; kosong bila sesinya tidak dikenal."""
        try:
            return self._graph.call("GET", video_id, token, params={"fields": "status"}).get("status") or {}
        except UnknownObjectError:
            return {}

    def _wait(self, video_id: str, token: str, hooks: PublishHooks) -> PublishResult:
        deadline = monotonic() + PUBLISH_TIMEOUT_S
        while True:
            try:
                state = self._status(video_id, token)
            except PublisherTransientError:
                state = {}
            if _failed(state):
                hooks.save_state(**CLEARED)
                errors = (_phase(state, p).get("error") or {} for p in ("processing", "publishing"))
                reason = next((str(e["message"])[:200] for e in errors if e.get("message")), None)
                raise PublisherError(f"Facebook gagal memproses video: {reason or state.get('video_status')}")
            if _published(state):
                return PublishResult(video_id, f"https://www.facebook.com/reel/{video_id}",
                                     posted_as_private=False)
            if hooks.should_cancel() or monotonic() > deadline:
                raise PublisherError(MSG_MAYBE_POSTED)
            hooks.progress(90, "Facebook memproses Reel")
            sleep(POLL_S)
