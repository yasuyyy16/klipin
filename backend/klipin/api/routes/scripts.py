"""Ide & naskah faceless (P-10, P-11, keputusan #98)."""

from fastapi import APIRouter

from klipin import script_video, scripts
from klipin.api.deps import DbSession
from klipin.api.schemas.jobs import JobResponse
from klipin.api.schemas.scripts import (
    SceneVisualRequest,
    ScriptAnimateRequest,
    ScriptCreateRequest,
    ScriptPatchRequest,
    ScriptVideoPatchRequest,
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


@router.get("/scripts/{script_id}/video")
def script_video_state(script_id: int, db: DbSession) -> dict:
    return script_video.serialize(db, script_id)


@router.post("/scripts/{script_id}/voice", status_code=202)
def voice_script(script_id: int, db: DbSession) -> JobResponse:
    return JobResponse.model_validate(script_video.start_voice(db, script_id))


@router.put("/scripts/{script_id}/scenes/{index}/visual")
def scene_visual(script_id: int, index: int, body: SceneVisualRequest, db: DbSession) -> dict:
    script_video.set_visual(db, script_id, index, body.asset_id)
    return script_video.serialize(db, script_id)


@router.patch("/scripts/{script_id}/video")
def patch_script_video(script_id: int, body: ScriptVideoPatchRequest, db: DbSession) -> dict:
    script_video.set_options(db, script_id, body.model_dump(exclude_unset=True))
    return script_video.serialize(db, script_id)


@router.post("/scripts/{script_id}/render", status_code=202)
def render_script(script_id: int, db: DbSession) -> JobResponse:
    return JobResponse.model_validate(script_video.start_render(db, script_id))


@router.post("/scripts/{script_id}/animate", status_code=202)
def animate_script(script_id: int, body: ScriptAnimateRequest, db: DbSession) -> JobResponse:
    return JobResponse.model_validate(
        script_video.start_animate(db, script_id, body.scene, body.note))
