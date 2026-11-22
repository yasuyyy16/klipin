"""Skema Pydantic untuk dialog unggah, Paket Unggah manual, dan mark-posted (06-api.md)."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class UploadItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platform: Literal["youtube", "tiktok", "instagram", "facebook"]
    mode: Literal["manual", "auto"] = "manual"
    title: str | None = None
    caption: str | None = None
    hashtags: list[str] | None = None
    visibility: Literal["private", "unlisted", "public", "followers"] | None = None


class CreateUploadsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[UploadItemRequest] = Field(min_length=1, max_length=4)


class MarkPostedRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    external_url: str | None = None
