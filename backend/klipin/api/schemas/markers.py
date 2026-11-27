"""Skema request Penanda Live (06-api.md)."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, field_validator

from klipin.api.errors import user_error


class CreateMarkerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["last_n_seconds", "start_end"]
    seconds: int | None = None

    @field_validator("seconds")
    @classmethod
    def _validate_seconds(cls, v: int | None) -> int | None:
        if v is not None and not 15 <= v <= 180:
            raise user_error("Pilih durasi antara 15 dan 180 detik.")
        return v


class FinishMarkerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    end: bool

    @field_validator("end")
    @classmethod
    def _must_be_true(cls, v: bool) -> bool:
        if not v:
            raise user_error("Field end harus bernilai true.")
        return v
