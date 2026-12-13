"""Alur otomatis video faceless (P-13, keputusan #101). Pengaturannya lewat PATCH /settings."""

from collections.abc import Callable

from fastapi import APIRouter

from klipin import automation
from klipin.api.deps import DbSession
from klipin.api.errors import ApiError

router = APIRouter(prefix="/api/v1/automation", tags=["automation"])
ACTIONS: dict[str, Callable] = {"approve": automation.approve, "resume": automation.resume,
                                "cancel": automation.cancel}


@router.get("")
def get_automation(db: DbSession) -> dict:
    return automation.overview(db)


@router.post("/runs", status_code=202)
def start_run(db: DbSession) -> dict:
    automation.start(db)
    return automation.overview(db)


@router.post("/runs/{run_id}/{action}")
def change_run(run_id: int, action: str, db: DbSession) -> dict:
    if action not in ACTIONS:
        raise ApiError(404, "NOT_FOUND", "Tindakan tidak ditemukan.")
    ACTIONS[action](db, run_id)
    return automation.overview(db)
