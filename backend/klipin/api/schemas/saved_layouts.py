from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from klipin.api.errors import user_error

LayoutName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


class SavedLayoutCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: LayoutName
    clip_id: int = Field(ge=1)


class SavedLayoutPatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: LayoutName | None = None
    clip_id: int | None = Field(None, ge=1)  # timpa isi dari Klip ini

    @model_validator(mode="after")
    def _not_empty(self) -> "SavedLayoutPatchRequest":
        if self.name is None and self.clip_id is None:
            raise user_error("Isi nama baru atau Klip sumber.")
        return self


class ClipApplyLayoutRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    saved_layout_id: int = Field(ge=1)
    apply_to_stream_clips: bool = False
