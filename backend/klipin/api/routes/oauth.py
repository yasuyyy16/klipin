"""Akun Unggah & OAuth (FR-019). Callback di root: dilindungi `state` sekali pakai, bukan token sesi."""

import re
from typing import Literal

from fastapi import APIRouter
from fastapi.responses import HTMLResponse, RedirectResponse
from pydantic import BaseModel, Field, field_validator

from klipin.api.deps import DbSession
from klipin.api.errors import user_error
from klipin.config import get_config
from klipin.publishing import oauth

Platform = Literal["youtube", "tiktok", "instagram", "facebook"]
TargetPlatform = Literal["instagram", "facebook"]
STATE_ERROR_HTML = (
    "<!DOCTYPE html><html lang=\"id\"><meta charset=\"utf-8\"><title>Klipin</title>"
    "<p>Tautan koneksi tidak valid atau sudah kedaluwarsa. Ulangi \"Hubungkan\" dari Pengaturan "
    "Klipin.</p></html>"
)

router = APIRouter(prefix="/api/v1", tags=["upload-accounts"])
callback_router = APIRouter(tags=["oauth"])


class ChooseTargetRequest(BaseModel):
    target_id: str = Field(min_length=1, max_length=64)


class GoogleClientRequest(BaseModel):
    client_id: str
    client_secret: str

    # Panjang dibatasi karena disimpan bersama token dalam satu entri Credential Manager (2560 byte).
    @field_validator("client_id")
    @classmethod
    def _client_id(cls, value: str) -> str:
        value = value.strip()
        if not re.fullmatch(r"[\w-]{1,120}\.apps\.googleusercontent\.com", value, re.ASCII):
            raise user_error("Client ID Google berakhiran .apps.googleusercontent.com. Salin lengkap dari Google Cloud.")
        return value

    @field_validator("client_secret")
    @classmethod
    def _client_secret(cls, value: str) -> str:
        value = value.strip()
        if not re.fullmatch(r"[!-~]{1,128}", value):
            raise user_error("Isi client secret tanpa spasi, maksimal 128 karakter.")
        return value


@router.get("/upload-accounts")
def list_upload_accounts(db: DbSession) -> dict:
    return oauth.list_accounts(db, get_config())


@router.post("/upload-accounts/{account_id}/default")
def set_default_upload_account(account_id: int, db: DbSession) -> dict:
    return oauth.set_default(db, account_id)


@router.delete("/upload-accounts/{account_id}")
def disconnect_upload_account(account_id: int, db: DbSession) -> dict:
    return oauth.disconnect(db, get_config(), account_id)


@router.get("/oauth/{platform}/start")
def start_oauth(platform: Platform, db: DbSession, account_id: int | None = None) -> dict:
    client = oauth.saved_client(db, platform, account_id) if account_id is not None else None
    return {"authorize_url": oauth.start(get_config(), platform, client)}


@router.post("/oauth/youtube/start")
def start_youtube_with_client(body: GoogleClientRequest) -> dict:
    return {"authorize_url": oauth.start(get_config(), "youtube", body.model_dump())}


@router.get("/oauth/{platform}/targets")
def get_oauth_targets(platform: TargetPlatform) -> dict:
    return oauth.list_targets(platform)


@router.post("/oauth/{platform}/targets", status_code=201)
def post_oauth_target(platform: TargetPlatform, body: ChooseTargetRequest, db: DbSession) -> dict:
    return oauth.choose_target(db, platform, body.target_id)


@callback_router.get("/oauth/callback/{platform}", include_in_schema=False, response_model=None)
def oauth_callback(platform: Platform, db: DbSession, code: str | None = None,
                   state: str | None = None, error: str | None = None
                   ) -> RedirectResponse | HTMLResponse:
    try:
        target = oauth.callback(db, get_config(), platform, code=code, state=state, error=error)
    except oauth.OAuthStateError:
        return HTMLResponse(STATE_ERROR_HTML, status_code=400)
    return RedirectResponse(target, status_code=302)
