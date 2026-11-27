"""Pustaka file media untuk editor Klip (FR-028)."""

import secrets
from typing import Annotated

from fastapi import APIRouter, Query, Request
from fastapi.concurrency import run_in_threadpool

from klipin import assets
from klipin.api.deps import DbSession
from klipin.api.errors import ApiError
from klipin.media import waveform

router = APIRouter(prefix="/api/v1/assets", tags=["assets"])


@router.get("")
def list_assets(db: DbSession) -> dict:
    return {"items": assets.list_assets(db)}


@router.post("", status_code=201)
async def upload_asset(
    request: Request, db: DbSession,
    name: Annotated[str, Query(min_length=1, max_length=255)],
) -> dict:
    """Isi file dikirim mentah sebagai body; `name` hanya untuk label dan ekstensi."""
    clean, ext, kind = assets.classify(name)
    folder = assets.assets_dir()
    folder.mkdir(parents=True, exist_ok=True)
    temp = folder / f".upload_{secrets.token_hex(8)}.{ext}"
    try:
        size = 0
        with temp.open("wb") as target:
            async for chunk in request.stream():
                size += len(chunk)
                if size > assets.MAX_BYTES[kind]:
                    raise assets.size_error(kind)
                await run_in_threadpool(target.write, chunk)
        if size == 0:
            raise assets.invalid("File kosong.")
        return await run_in_threadpool(assets.register, db, temp, clean, ext)
    finally:
        temp.unlink(missing_ok=True)


@router.get("/{asset_id}/waveform")
def asset_waveform(asset_id: int, db: DbSession,
                   from_ms: Annotated[int, Query(ge=0)] = 0,
                   to_ms: Annotated[int | None, Query(gt=0)] = None,
                   points: Annotated[int, Query(ge=1, le=waveform.MAX_POINTS)] = 200) -> dict:
    """Puncak amplitudo file audio/video pustaka (gambar gelombang di pustaka & timeline)."""
    asset = assets.get_asset(db, asset_id)
    if not asset.has_audio or not asset.duration_ms:
        raise ApiError(409, "INVALID_STATE", "File ini tidak punya suara.")
    end = min(asset.duration_ms, to_ms if to_ms is not None else asset.duration_ms)
    if end <= from_ms or end - from_ms > waveform.MAX_RANGE_MS:
        msg = "Rentang waveform maksimal 10 menit dan di dalam durasi file."
        raise ApiError(400, "VALIDATION_ERROR", msg, {"to_ms": msg})
    path = assets.file_path(asset.id, asset.ext)
    peaks = waveform.peaks(path, from_ms, end, points, assets.cache_dir(asset.id))
    return {"from_ms": from_ms, "to_ms": end, "peaks": peaks}


@router.delete("/{asset_id}")
def delete_asset(asset_id: int, db: DbSession) -> dict:
    assets.delete_asset(db, asset_id)
    return {"deleted": True}
