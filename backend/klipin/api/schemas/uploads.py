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
    upload_account_id: int | None = None


class CreateUploadsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    items: list[UploadItemRequest] = Field(min_length=1, max_length=4)


class MarkPostedRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    external_url: str | None = None


class GenerateCaptionsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    platforms: list[Literal["youtube", "tiktok", "instagram", "facebook"]] = Field(
        default_factory=lambda: ["youtube", "tiktok", "instagram", "facebook"],
        min_length=1,
        max_length=4,
    )
    force: bool = False


class CaptionPlatformPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = None
    caption: str | None = None
    hashtags: list[str] | None = None


class PatchCaptionsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    youtube: CaptionPlatformPatch | None = None
    tiktok: CaptionPlatformPatch | None = None
    instagram: CaptionPlatformPatch | None = None
    facebook: CaptionPlatformPatch | None = None
