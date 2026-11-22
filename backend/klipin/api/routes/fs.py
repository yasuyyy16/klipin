"""Endpoint penjelajah file lokal (FR-002, 06-api.md)."""

from fastapi import APIRouter

from klipin import fs

router = APIRouter(prefix="/api/v1/fs", tags=["fs"])


@router.get("/list")
def list_fs(path: str | None = None) -> dict:
    return fs.list_directory(path)
