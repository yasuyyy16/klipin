"""Endpoint CRUD Gaya Subtitle (`GET/POST/PATCH/DELETE /subtitle-styles`, FR-017)."""

from fastapi import APIRouter

from klipin.api.deps import DbSession
from klipin.api.errors import ApiError
from klipin.api.schemas.styles import (
    STYLE_FIELDS,
    SubtitleStyleCreateRequest,
    SubtitleStylePatchRequest,
)
from klipin.subtitles import styles

router = APIRouter(prefix="/api/v1/subtitle-styles", tags=["subtitle-styles"])


@router.get("")
def list_subtitle_styles(db: DbSession) -> dict:
    return {"items": styles.list_styles(db)}


@router.post("", status_code=201)
def create_subtitle_style(body: SubtitleStyleCreateRequest, db: DbSession) -> dict:
    return styles.create_style(db, body.model_dump(exclude_none=True))


@router.patch("/{style_id}")
def patch_subtitle_style(style_id: int, body: SubtitleStylePatchRequest, db: DbSession) -> dict:
    changes = body.model_dump(exclude_unset=True)
    nulls = {k: "Wajib diisi." for k in STYLE_FIELDS if k in changes and changes[k] is None}
    if nulls:
        raise ApiError(400, "VALIDATION_ERROR", "Input tidak valid.", nulls)
    return styles.patch_style(db, style_id, changes)


@router.delete("/{style_id}")
def delete_subtitle_style(style_id: int, db: DbSession) -> dict:
    return styles.delete_style(db, style_id)
