"""Ide & naskah faceless (P-10, P-11, keputusan #98)."""

from fastapi import APIRouter

from klipin import scripts
from klipin.api.deps import DbSession
from klipin.api.schemas.scripts import (
    ScriptCreateRequest,
    ScriptPatchRequest,
    ScriptWriteRequest,
)

router = APIRouter(prefix="/api/v1", tags=["scripts"])


@router.get("/scripts")
def list_scripts(db: DbSession) -> dict:
    return {"items": scripts.list_scripts(db)}


@router.post("/scripts", status_code=201)
def create_script(body: ScriptCreateRequest, db: DbSession) -> dict:
    return scripts.create(db, body.model_dump())


@router.patch("/scripts/{script_id}")
def patch_script(script_id: int, body: ScriptPatchRequest, db: DbSession) -> dict:
    return scripts.update(db, script_id, body.model_dump(exclude_none=True))


@router.delete("/scripts/{script_id}")
def delete_script(script_id: int, db: DbSession) -> dict:
    scripts.delete(db, script_id)
    return {"deleted": True}


@router.post("/scripts/{script_id}/write")
def write_script(script_id: int, db: DbSession, body: ScriptWriteRequest | None = None) -> dict:
    return scripts.write(db, script_id, body.note if body else "")


@router.post("/scripts/{script_id}/approve")
def approve_script(script_id: int, db: DbSession) -> dict:
    return scripts.set_status(db, script_id, "approved")


@router.post("/scripts/{script_id}/reject")
def reject_script(script_id: int, db: DbSession) -> dict:
    return scripts.set_status(db, script_id, "rejected")


@router.post("/scripts/{script_id}/reopen")
def reopen_script(script_id: int, db: DbSession) -> dict:
    return scripts.set_status(db, script_id, "review")
