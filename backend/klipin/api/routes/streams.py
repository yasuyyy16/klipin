from typing import Annotated

from fastapi import APIRouter, Query
from fastapi.responses import JSONResponse

from klipin import storage, streams
from klipin.api.deps import DbSession
from klipin.api.errors import ApiError
from klipin.api.schemas.jobs import JobResponse
from klipin.api.schemas.streams import (
    StreamCreateRequest,
    StreamCreateResponse,
    StreamDetailResponse,
    StreamInspectRequest,
    StreamInspectResponse,
    StreamListResponse,
    StreamLocalCreateRequest,
    StreamLocalCreateResponse,
)

router = APIRouter(prefix="/api/v1/streams", tags=["streams"])
STREAM_STATUSES = {"queued", "downloading", "recording", "processing", "ready", "failed"}


@router.post("/inspect")
def inspect_stream(body: StreamInspectRequest, db: DbSession) -> StreamInspectResponse:
    return StreamInspectResponse.model_validate(streams.inspect_response(db, body.url))


@router.post("", status_code=201)
def create_stream(body: StreamCreateRequest, db: DbSession) -> StreamCreateResponse:
    if body.mode == "live":
        stream, job = streams.create_live(db, body.url, body.live_analysis_enabled)
    else:
        stream, job = streams.create_vod(db, body.url, light_mode=body.light_mode)
    return StreamCreateResponse(stream=streams.summaries(db, [stream])[0],
                                job=JobResponse.model_validate(job))


@router.post("/local", status_code=201)
def create_local_stream(body: StreamLocalCreateRequest, db: DbSession) -> StreamLocalCreateResponse:
    stream, detect_job, transcribe_job = streams.create_local(
        db,
        body.path,
        channel_id=body.channel_id,
        copy_to_workdir=body.copy_to_workdir,
    )
    detect_resp = JobResponse.model_validate(detect_job)
    transcribe_resp = JobResponse.model_validate(transcribe_job)
    return StreamLocalCreateResponse(
        stream=streams.summaries(db, [stream])[0],
        job=detect_resp,
        jobs=[detect_resp, transcribe_resp],
    )


@router.get("")
def list_streams(db: DbSession, status: str | None = None,
                 limit: Annotated[int, Query(ge=1, le=200)] = 50,
                 offset: Annotated[int, Query(ge=0)] = 0) -> StreamListResponse:
    statuses = [s.strip() for s in status.split(",") if s.strip()] if status else None
    if statuses and not set(statuses) <= STREAM_STATUSES:
        raise ApiError(400, "VALIDATION_ERROR", "Input tidak valid.",
                       {"status": "Nilai tidak valid."})
    items, total = streams.list_streams(db, statuses, limit, offset)
    return StreamListResponse(items=streams.summaries(db, items), total=total)


@router.get("/{stream_id}")
def get_stream(stream_id: int, db: DbSession) -> StreamDetailResponse:
    return StreamDetailResponse.model_validate(
        streams.detail(db, streams.get_stream(db, stream_id)))


@router.post("/{stream_id}/stop")
def stop_stream(stream_id: int, db: DbSession) -> JSONResponse:
    stream, stopping = streams.stop_live(db, stream_id)
    message = (
        "Rekaman dihentikan, segmen sedang digabung."
        if stopping
        else "Rekaman live sudah berhenti."
    )
    return JSONResponse(
        content={
            "stream": {"id": stream.id, "status": stream.status},
            "message": message,
        },
        status_code=202 if stopping else 200,
    )


@router.post("/{stream_id}/rescore", status_code=202)
def rescore_stream(stream_id: int, db: DbSession) -> dict:
    return {"job": JobResponse.model_validate(streams.rescore(db, stream_id))}


@router.delete("/{stream_id}/source-video")
def delete_stream_source_video(
    stream_id: int,
    db: DbSession,
    confirm: bool = False,
) -> dict:
    if confirm:
        return storage.delete_source_video(db, stream_id)
    return storage.preview_delete_source_video(db, stream_id)


@router.delete("/{stream_id}")
def delete_stream(
    stream_id: int,
    db: DbSession,
    confirm: bool = False,
) -> dict:
    return storage.delete_stream(db, stream_id, confirm=confirm)
