from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

Topic = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
LongText = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]


class Scene(BaseModel):
    model_config = ConfigDict(extra="forbid")

    narration: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1,
                                                max_length=1000)]
    visual: LongText = ""
    check: LongText = ""
    suggestion: LongText = ""
    resolved: bool = False
    asset_id: int | None = None
    animation_id: int | None = None


class ScriptCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: Topic
    notes: LongText = ""
    language: Literal["id", "en"] = "id"
    target_seconds: int = Field(60, ge=15, le=180)


class ScriptPatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    topic: Topic | None = None
    notes: LongText | None = None
    language: Literal["id", "en"] | None = None
    target_seconds: int | None = Field(None, ge=15, le=180)
    title: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] | None = None
    scenes: list[Scene] | None = Field(None, min_length=1, max_length=40)


class ScriptWriteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""


class SceneVisualRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    asset_id: int | None


class ScriptVideoPatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    subtitle_style_id: int | None = None
    palette: Literal["navy", "forest", "maroon", "paper"] | None = None


class ScriptAnimateRequest(BaseModel):
    """`scene` kosong = semua adegan yang belum punya visual."""

    model_config = ConfigDict(extra="forbid")

    scene: int | None = Field(None, ge=0)
    note: Annotated[str, StringConstraints(strip_whitespace=True, max_length=500)] = ""
