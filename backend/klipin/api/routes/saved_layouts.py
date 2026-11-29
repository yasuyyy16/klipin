"""Layout Tersimpan (FR-030)."""

from fastapi import APIRouter

from klipin import saved_layouts
from klipin.api.deps import DbSession
from klipin.api.schemas.saved_layouts import (
    ClipApplyLayoutRequest,
    SavedLayoutCreateRequest,
    SavedLayoutPatchRequest,
)

router = APIRouter(prefix="/api/v1", tags=["saved-layouts"])


@router.get("/saved-layouts")
def list_saved_layouts(db: DbSession) -> dict:
    return {"items": saved_layouts.list_layouts(db)}


@router.post("/saved-layouts", status_code=201)
def create_saved_layout(body: SavedLayoutCreateRequest, db: DbSession) -> dict:
    return saved_layouts.create(db, body.name, body.clip_id)


@router.patch("/saved-layouts/{layout_id}")
def patch_saved_layout(layout_id: int, body: SavedLayoutPatchRequest, db: DbSession) -> dict:
    return saved_layouts.update(db, layout_id, body.name, body.clip_id)


@router.delete("/saved-layouts/{layout_id}")
def delete_saved_layout(layout_id: int, db: DbSession) -> dict:
    saved_layouts.delete(db, layout_id)
    return {"deleted": True}


@router.post("/clips/{clip_id}/apply-layout")
def apply_saved_layout(clip_id: int, body: ClipApplyLayoutRequest, db: DbSession) -> dict:
    return saved_layouts.apply(db, clip_id, body.saved_layout_id, body.apply_to_stream_clips)
