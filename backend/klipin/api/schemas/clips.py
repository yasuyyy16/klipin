from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from klipin.api.errors import user_error


class SubtitleOverrides(BaseModel):
    """05-database.md §6.3; kunci `words` = id Kata Transkrip, "" = kata disembunyikan."""

    model_config = ConfigDict(extra="forbid")

    words: dict[str, str] = Field(default_factory=dict)
    line_breaks_after_word_ids: list[int] = Field(default_factory=list)
    position_x_pct: int | None = Field(None, ge=10, le=90)
    position_y_pct: int | None = Field(None, ge=5, le=95)
    enabled: bool | None = None

    @model_validator(mode="after")
    def _ids(self) -> "SubtitleOverrides":
        if not all(k.isdigit() for k in self.words):
            raise user_error("Kunci `words` harus id Kata Transkrip.")
        if any(len(v) > 100 for v in self.words.values()):
            raise user_error("Teks pengganti kata maksimal 100 karakter.")
        return self


class TranslatedLine(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    text: str = Field(max_length=300)


class FrameCropInput(BaseModel):
    """Area tampil 16:9 (FR-031): pecahan 0–1 frame sumber."""

    model_config = ConfigDict(extra="forbid")

    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    w: float = Field(gt=0, le=1)
    h: float = Field(gt=0, le=1)


class ClipPatchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_ms: int | None = Field(None, ge=0)
    end_ms: int | None = Field(None, gt=0)
    layout_preset_id: int | None = Field(None, ge=1)
    subtitle_style_id: int | None = Field(None, ge=1)
    subtitle_language: Literal["source", "id"] | None = None
    title: str | None = Field(None, max_length=100)
    subtitle_overrides: SubtitleOverrides | None = None
    translated_lines: list[TranslatedLine] | None = None
    aspect_ratio: Literal["9:16", "16:9"] | None = None
    frame_crop: FrameCropInput | None = None


class ClipLayerInput(BaseModel):
    """Satu lapisan edit (FR-028); waktu relatif terhadap awal Klip."""

    model_config = ConfigDict(extra="forbid")

    asset_id: int = Field(ge=1)
    role: Literal["overlay", "audio", "intro", "outro"]
    start_ms: int = Field(0, ge=0, le=600_000)
    duration_ms: int | None = Field(None, ge=100, le=600_000)
    trim_start_ms: int = Field(0, ge=0)
    fit: Literal["box", "full"] = "box"
    x_pct: float = Field(50, ge=0, le=100)
    y_pct: float = Field(50, ge=0, le=100)
    width_pct: float = Field(40, ge=5, le=100)
    volume_pct: int = Field(100, ge=0, le=200)
    loop: bool = False


class ClipSegmentInput(BaseModel):
    """Satu potongan video sumber yang dipakai (FR-029), ms relatif awal Stream Sumber."""

    model_config = ConfigDict(extra="forbid")

    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)
    # kecepatan putar (nada suara tetap) & transisi di ujung potongan ke potongan berikutnya
    speed: float = Field(1.0, ge=0.5, le=2.0)
    transition: Literal["none", "fade_black", "fade_white"] = "none"


class ClipTextInput(BaseModel):
    """Teks bebas di atas video (FR-029); waktu = waktu hasil, posisi = titik tengah teks.

    Teks berisi spasi saja diterima (sedang diketik ulang di editor) tetapi tidak dirender.
    """

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=200)
    start_ms: int = Field(0, ge=0)
    duration_ms: int = Field(ge=100, le=600_000)
    x_pct: float = Field(50, ge=0, le=100)
    y_pct: float = Field(20, ge=0, le=100)
    font_size: int = Field(80, ge=24, le=200)
    color: str = Field("#FFFFFF", pattern=r"^#[0-9A-Fa-f]{6}$")
    outline_color: str = Field("#000000", pattern=r"^#[0-9A-Fa-f]{6}$")
    outline_width: int = Field(4, ge=0, le=12)


class ClipEditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    segments: list[ClipSegmentInput] | None = Field(None, min_length=1, max_length=50)
    layers: list[ClipLayerInput] = Field(max_length=20)
    source_volume_pct: int = Field(100, ge=0, le=200)
    # None = teks tidak diubah (klien lama yang belum mengenal teks tetap aman)
    texts: list[ClipTextInput] | None = Field(None, max_length=20)


NOT_NULLABLE = ("start_ms", "end_ms", "layout_preset_id", "subtitle_style_id", "subtitle_language",
                "aspect_ratio")


class ClipCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_ms: int = Field(ge=0)
    end_ms: int = Field(gt=0)


class SnapRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    edge: Literal["start", "end"]
    position_ms: int = Field(ge=0)


class TranslateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target: Literal["id"] = "id"
    force: bool = False


class PreviewRenderRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    at_ms: int | None = Field(None, ge=0)


class PreparePreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    start_ms: int | None = Field(None, ge=0)
    end_ms: int | None = Field(None, ge=1)
