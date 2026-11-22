"""Endpoint Penanda Live (FR-004, 06-api.md)."""

from fastapi import APIRouter

from klipin import markers
from klipin.api.deps import DbSession
from klipin.api.schemas.markers import CreateMarkerRequest, FinishMarkerRequest

router = APIRouter(prefix="/api/v1", tags=["markers"])


@router.post("/streams/{stream_id}/markers", status_code=201)
def create_marker(stream_id: int, body: CreateMarkerRequest, db: DbSession) -> dict:
    return markers.create_marker(db, stream_id, kind=body.kind, seconds=body.seconds)


@router.patch("/markers/{marker_id}")
def finish_marker(marker_id: int, body: FinishMarkerRequest, db: DbSession) -> dict:
    return markers.finish_marker(db, marker_id, end=body.end)


@router.get("/streams/{stream_id}/markers")
def list_markers(stream_id: int, db: DbSession) -> dict:
    return {"items": markers.list_markers(db, stream_id)}
