"""Skema Pydantic CRUD Gaya Subtitle (`05-database.md`, `06-api.md`, FR-017)."""

import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from klipin.api.errors import user_error

HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
STYLE_FIELDS = (
    "name",
    "mode",
    "font_family",
    "font_size",
    "primary_color",
    "highlight_color",
    "outline_color",
    "outline_width",
    "uppercase",
    "max_words_per_line",
    "max_chars_per_line",
    "position_pct",
)


class _StyleFieldsBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["sentence", "word_highlight"] | None = None
    font_family: str | None = None
    font_size: int | None = Field(None, ge=24, le=160)
    primary_color: str | None = None
    highlight_color: str | None = None
    outline_color: str | None = None
    outline_width: int | None = Field(None, ge=0, le=12)
    uppercase: bool | None = None
    max_words_per_line: int | None = Field(None, ge=1, le=8)
    max_chars_per_line: int | None = Field(None, ge=10, le=60)
    position_pct: int | None = None

    @field_validator("font_family")
    @classmethod
    def _clean_font(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip()
        if not 1 <= len(cleaned) <= 60:
            raise user_error("Nama font wajib 1–60 karakter.")
        return cleaned

    @field_validator("primary_color", "highlight_color", "outline_color")
    @classmethod
    def _hex_color(cls, v: str | None) -> str | None:
        if v is None:
            return None
        cleaned = v.strip().upper()
        if not HEX_RE.match(cleaned):
            raise user_error("Warna harus format hex #RRGGBB.")
        return cleaned

    @field_validator("position_pct")
    @classmethod
    def _check_position(cls, v: int | None) -> int | None:
        if v is None:
            return None
        if not 5 <= v <= 95:
            raise user_error("Posisi subtitle harus 5–95%.")
        return v


def _clean_name(v: str | None) -> str | None:
    if v is None:
        return None
    cleaned = v.strip()
    if not 1 <= len(cleaned) <= 60:
        raise user_error("Nama gaya subtitle wajib 1–60 karakter.")
    return cleaned


class SubtitleStyleCreateRequest(_StyleFieldsBase):
    name: str
    source_style_id: int | None = Field(None, ge=1)

    @field_validator("name")
    @classmethod
    def _valid_name(cls, v: str) -> str:
        res = _clean_name(v)
        assert res is not None
        return res


class SubtitleStylePatchRequest(_StyleFieldsBase):
    name: str | None = None

    @field_validator("name")
    @classmethod
    def _valid_name(cls, v: str | None) -> str | None:
        return _clean_name(v)
