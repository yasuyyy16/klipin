from dataclasses import asdict
from typing import Literal

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict, Field, model_validator

from klipin import system, usage
from klipin.api.deps import DbSession
from klipin.api.errors import ApiError, user_error
from klipin.config import get_config
from klipin.db.backup import backup_dir
from klipin.doctor import run_checks

router = APIRouter(prefix="/api/v1/system", tags=["system"])


class OpenFolderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target: Literal["output", "clip", "stream"]
    clip_id: int | None = Field(None, ge=1)
    stream_id: int | None = Field(None, ge=1)

    @model_validator(mode="after")
    def _check_target_id(self) -> "OpenFolderRequest":
        if self.target == "clip" and self.clip_id is None:
            raise user_error("clip_id wajib diisi untuk membuka folder klip.")
        if self.target == "stream" and self.stream_id is None:
            raise user_error("stream_id wajib diisi untuk membuka folder stream.")
        return self


class CookiesPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str


@router.get("/health")
def health() -> dict:
    """Setara `klipin doctor`, tanpa cek port (port sedang dipakai server ini sendiri)."""
    cfg = get_config()
    checks = [asdict(c) for c in run_checks(cfg, include_port=False)]
    return {"ok": all(c["ok"] for c in checks), "checks": checks,
            "home": str(cfg.klipin_home), "backup_dir": str(backup_dir(cfg.klipin_home))}


@router.get("/usage")
def get_usage(db: DbSession) -> dict:
    return {"days": usage.USAGE_DAYS, "transcribed_ms": usage.transcribed_ms(db.connection())}


@router.post("/update-ytdlp")
def update_ytdlp() -> dict:
    try:
        return system.update_ytdlp()
    except system.UpdateError as exc:
        raise ApiError(502, "UPSTREAM_ERROR", str(exc)) from exc


@router.post("/open-folder")
def open_folder(body: OpenFolderRequest, db: DbSession) -> dict:
    return system.open_folder(db, body.target, clip_id=body.clip_id, stream_id=body.stream_id)


@router.get("/cookies")
def get_cookies() -> dict:
    return system.cookies_status()


@router.put("/cookies")
def put_cookies(body: CookiesPayload) -> dict:
    return system.save_cookies(body.content)


@router.delete("/cookies")
def delete_cookies() -> dict:
    return system.delete_cookies()
