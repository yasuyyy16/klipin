"""Endpoint dialog unggah, Unggahan manual/otomatis, mark-posted, coba lagi, & riwayat (FR-020, FR-025, FR-026)."""

from typing import Annotated

from fastapi import APIRouter, Query

from klipin.api.deps import DbSession
from klipin.api.errors import ApiError
from klipin.api.schemas.uploads import (
    CreateUploadsRequest,
    GenerateCaptionsRequest,
    MarkPostedRequest,
    PatchCaptionsRequest,
)
from klipin.publishing import captions, manual

router = APIRouter(prefix="/api/v1", tags=["uploads"])


@router.get("/clips/{clip_id}/upload-dialog")
def get_upload_dialog(clip_id: int, db: DbSession) -> dict:
    return manual.get_upload_dialog(db, clip_id)


@router.post("/clips/{clip_id}/captions")
def generate_clip_captions(
    clip_id: int,
    db: DbSession,
    body: GenerateCaptionsRequest | None = None,
) -> dict:
    req = body or GenerateCaptionsRequest()
    return captions.generate_captions(db, clip_id, platforms=list(req.platforms), force=req.force)


@router.patch("/clips/{clip_id}/captions")
def patch_clip_captions(
    clip_id: int,
    body: PatchCaptionsRequest,
    db: DbSession,
) -> dict:
    updates = {
        k: v.model_dump(exclude_unset=True)
        for k, v in (
            ("youtube", body.youtube),
            ("tiktok", body.tiktok),
            ("instagram", body.instagram),
            ("facebook", body.facebook),
        )
        if v is not None
    }
    return captions.patch_captions(db, clip_id, updates)


@router.post("/clips/{clip_id}/uploads", status_code=201)
def create_uploads(clip_id: int, body: CreateUploadsRequest, db: DbSession) -> dict:
    return manual.create_uploads(db, clip_id, [item.model_dump() for item in body.items])


UPLOAD_STATUSES = {"pending", "uploading", "uploaded", "failed"}


@router.get("/uploads")
def list_uploads(db: DbSession, status: str | None = None,
                 limit: Annotated[int, Query(ge=1, le=200)] = 50) -> dict:
    """Riwayat Unggahan lintas Klip (baca saja, keputusan #85)."""
    statuses = [s.strip() for s in status.split(",") if s.strip()] if status else None
    if statuses and not set(statuses) <= UPLOAD_STATUSES:
        raise ApiError(400, "VALIDATION_ERROR", "Input tidak valid.", {"status": "Nilai tidak valid."})
    return manual.list_all_uploads(db, statuses, limit)


@router.get("/clips/{clip_id}/uploads")
def list_clip_uploads(clip_id: int, db: DbSession) -> dict:
    return manual.list_clip_uploads(db, clip_id)


@router.post("/uploads/{upload_id}/mark-posted")
def mark_upload_posted(
    upload_id: int,
    db: DbSession,
    body: MarkPostedRequest | None = None,
) -> dict:
    return manual.mark_upload_posted(db, upload_id, body.external_url if body is not None else None)


@router.post("/uploads/{upload_id}/retry", status_code=201)
def retry_upload(upload_id: int, db: DbSession) -> dict:
    return manual.retry_upload(db, upload_id)


@router.post("/uploads/{upload_id}/switch-manual", status_code=201)
def switch_upload_to_manual(upload_id: int, db: DbSession) -> dict:
    return manual.switch_to_manual(db, upload_id)


@router.delete("/uploads/{upload_id}")
def delete_upload(upload_id: int, db: DbSession, confirm: bool = False) -> dict:
    return manual.delete_upload(db, upload_id, confirm=confirm)
