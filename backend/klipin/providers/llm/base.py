"""Antarmuka `HighlightJudge` (ADR-003, INT-05 `judge_highlight`, FR-011).

Penilai menerima satu jendela (transkrip ±90 detik + angka Sinyal) dan mengembalikan
`JudgeResult`: `done` + `Judgement` tervalidasi, `invalid` (respons gagal validasi 2×), atau
`failed` (error sementara habis/penolakan). `JudgeUnavailable` = LLM tidak bisa dipakai sama
sekali (key/model/izin) → skor memakai Audio + Chat saja ("skor parsial", INT-05 Fallback).
"""

import re
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

Category = Literal["lucu", "hype", "kontroversial", "informatif", "emosional", "lainnya"]
CATEGORIES: tuple[str, ...] = ("lucu", "hype", "kontroversial", "informatif", "emosional",
                               "lainnya")
MSG_NO_KEY = "API key LLM belum diisi. Skor memakai Sinyal Audio dan Chat saja."
MSG_NO_MODEL = ("Model LLM untuk menilai highlight belum dipilih di Pengaturan. "
                "Skor memakai Sinyal Audio dan Chat saja.")
MSG_TRANSLATE_NO_KEY = "API key LLM belum diisi. Buka Pengaturan untuk mengisi API key."
MSG_TRANSLATE_NO_MODEL = "Model LLM untuk menerjemahkan subtitle belum dipilih di Pengaturan."
MSG_TRANSLATE_FAILED = "Terjemahan gagal, subtitle memakai bahasa asli."
MSG_CHECK_NO_MODEL = "Model LLM untuk subtitle belum dipilih di Pengaturan."
MSG_CHECK_FAILED = "Subtitle gagal dicek."
MSG_CAPTION_NO_KEY = "API key LLM belum diisi."
MSG_CAPTION_NO_MODEL = "Model LLM untuk menulis caption belum dipilih di Pengaturan."
MSG_CAPTION_FAILED = "Draf otomatis tidak tersedia."
MSG_SCRIPT_NO_KEY = "API key LLM belum diisi. Buka Pengaturan untuk mengisi API key."
MSG_SCRIPT_NO_MODEL = "Model LLM untuk menulis naskah belum dipilih di Pengaturan."
MSG_ANIMATE_NO_MODEL = "Model LLM untuk membuat animasi belum dipilih di Pengaturan."
MSG_SCRIPT_FAILED = "Naskah gagal ditulis."


@dataclass(frozen=True)
class WindowInput:
    """Satu jendela untuk dinilai. Waktu transkrip relatif awal `start_ms` (detik)."""

    key: int  # id jendela / indeks, untuk memetakan hasil
    start_ms: int
    end_ms: int
    language: str | None
    transcript: list[str]  # baris "[12.4] S1: teks"
    audio_signal: float
    chat_signal: float | None
    layout_preset: str | None = None


class Judgement(BaseModel):
    """Skema output `judge_highlight` (07-integrasi.md INT-05), batas mengikuti 05-database."""

    model_config = ConfigDict(extra="forbid")

    score: int = Field(ge=0, le=100)
    category: Category
    reason: str = Field(min_length=1, max_length=200)
    suggested_start_s: float = Field(ge=0)
    suggested_end_s: float = Field(gt=0)
    title: str = Field(min_length=1, max_length=100)


@dataclass
class JudgeResult:
    status: Literal["done", "invalid", "failed"]
    judgement: Judgement | None = None
    detail: str = ""
    attempts: int = 0
    extra: dict = field(default_factory=dict)


class JudgeUnavailable(Exception):
    """LLM tidak bisa dipakai untuk seluruh Job; `str(e)` = pesan Bahasa Indonesia."""

    def __init__(self, message: str, detail: str = "") -> None:
        super().__init__(message)
        self.detail = detail


def failure_message(detail: str) -> str:
    """Pesan untuk Pengguna dari `detail` adapter; isi balasan penyedia hanya masuk log."""
    if m := re.match(r"HTTP (\d{3})", detail):
        code = int(m[1])
        if code == 429:
            return ("Penyedia LLM membatasi jumlah permintaan (HTTP 429). "
                    "Tunggu sebentar, lalu coba lagi.")
        if code >= 500:
            return (f"Penyedia LLM sedang tidak bisa melayani (HTTP {code}). Kalau memakai proxy "
                    "seperti 9Router, cek rute modelnya di dashboard proxy, atau pilih model lain "
                    "di Pengaturan.")
        return (f"Penyedia LLM menolak permintaan (HTTP {code}). Cek API key, alamat endpoint, "
                "dan nama model di Pengaturan.")
    if re.fullmatch(r"\w+(Error|Timeout)", detail):
        return "Penyedia LLM tidak menjawab. Pastikan proxy atau internet aktif, lalu coba lagi."
    return "Balasan AI tidak bisa dipakai. Coba lagi, atau ganti model di Pengaturan."


class HighlightJudge(ABC):
    name: str

    @abstractmethod
    def judge(self, window: WindowInput, *,
              should_cancel: Callable[[], bool] | None = None) -> JudgeResult:
        """Nilai satu jendela (termasuk coba ulang validasi 1× & error sementara)."""


@dataclass(frozen=True)
class TranslateLineInput:
    """Satu baris sumber dengan indeks urutan `i`."""

    i: int
    text: str


@dataclass(frozen=True)
class TranslateInput:
    """Payload terjemahan EN→ID: baris subtitle + 2 baris konteks sebelum/sesudah (INT-05)."""

    lines: list[TranslateLineInput]
    source_language: str | None = "en"
    context_before: list[str] = field(default_factory=list)
    context_after: list[str] = field(default_factory=list)


class TranslatedItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    i: int = Field(ge=0)
    text: str = Field(min_length=1, max_length=300)


class TranslationOutput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lines: list[TranslatedItem]


class TranslatorUnavailable(Exception):
    """LLM terjemahan belum dikonfigurasi (API key/model belum diisi)."""

    def __init__(self, message: str, detail: str = "") -> None:
        super().__init__(message)
        self.detail = detail


class TranslationError(Exception):
    """Terjemahan gagal setelah batas percobaan (HTTP 502 UPSTREAM_ERROR)."""

    def __init__(self, message: str = MSG_TRANSLATE_FAILED, detail: str = "") -> None:
        super().__init__(message)
        self.detail = detail


class Translator(ABC):
    name: str

    @abstractmethod
    def translate(self, inp: TranslateInput) -> list[str]:
        """Terjemahkan daftar baris berurutan; lempar TranslationError bila tetap gagal."""


@dataclass(frozen=True)
class SubtitleCheckInput:
    """Payload `check_subtitles`: kata yang tampil di subtitle, urut, beserta konteksnya (K-108)."""

    words: list[str]
    language: str
    stream_title: str
    channel_name: str | None = None
    context_before: str = ""
    context_after: str = ""


@dataclass(frozen=True)
class WordFix:
    """Saran mengganti kata `first` sampai `last` (indeks `SubtitleCheckInput.words`) dengan `text`."""

    first: int
    last: int
    text: str
    reason: str


class SubtitleCheckerUnavailable(Exception):
    """LLM pengecek subtitle belum dikonfigurasi; pesannya untuk Pengguna."""


class SubtitleCheckError(Exception):
    """Pengecekan gagal setelah batas percobaan; `detail` untuk log dan `failure_message`."""

    def __init__(self, message: str = MSG_CHECK_FAILED, detail: str = "") -> None:
        super().__init__(message)
        self.detail = detail


class SubtitleChecker(ABC):
    name: str

    @abstractmethod
    def check(self, inp: SubtitleCheckInput) -> list[WordFix]:
        """Cari kata yang mungkin salah dengar; daftar kosong bila tidak ada."""


@dataclass(frozen=True)
class PlatformLimit:
    """Batas karakter satu platform tujuan untuk tugas `write_captions`."""

    platform: str
    caption_max: int
    title_max: int | None = None


@dataclass(frozen=True)
class CaptionInput:
    """Payload `write_captions` (07-integrasi.md INT-05, FR-027)."""

    transcript: str
    title: str | None
    channel_name: str | None
    category: str | None
    language: str
    platforms: list[PlatformLimit]


@dataclass(frozen=True)
class PlatformCaptionDraft:
    """Hasil draf satu platform dari `CaptionWriter`."""

    caption: str
    hashtags: list[str]
    title: str | None = None


class CaptionWriterUnavailable(Exception):
    """LLM penulis caption belum dikonfigurasi (API key/model kosong)."""

    def __init__(self, message: str, detail: str = "") -> None:
        super().__init__(message)
        self.detail = detail


class CaptionWriterError(Exception):
    """Pembuatan draf caption gagal setelah batas percobaan."""

    def __init__(self, message: str = MSG_CAPTION_FAILED, detail: str = "") -> None:
        super().__init__(message)
        self.detail = detail


class CaptionWriter(ABC):
    name: str

    @abstractmethod
    def write(self, inp: CaptionInput) -> dict[str, PlatformCaptionDraft]:
        """Buat draf judul/caption/hashtag per platform yang diminta."""


@dataclass(frozen=True)
class SceneDraft:
    """Satu adegan naskah; `check` kosong = tidak ada yang perlu dicek."""

    narration: str
    visual: str
    check: str
    suggestion: str


@dataclass(frozen=True)
class ScriptDraft:
    title: str
    scenes: list[SceneDraft]


@dataclass(frozen=True)
class ScriptInput:
    """Payload `write_script`; `current` diisi saat menulis ulang (keputusan #98)."""

    topic: str
    notes: str
    language: str
    target_seconds: int
    current: ScriptDraft | None = None
    revision_note: str = ""


class ScriptWriterUnavailable(Exception):
    """LLM penulis naskah belum dikonfigurasi (API key/model kosong)."""


class ScriptWriterError(Exception):
    """Penulisan naskah gagal setelah batas percobaan; `detail` hanya untuk log."""

    def __init__(self, message: str = MSG_SCRIPT_FAILED, detail: str = "") -> None:
        super().__init__(message)
        self.detail = detail


class ScriptWriter(ABC):
    name: str

    @abstractmethod
    def write(self, inp: ScriptInput) -> ScriptDraft:
        """Tulis naskah per adegan dari satu ide, atau tulis ulang `inp.current`."""


@dataclass(frozen=True)
class AnimationSource:
    """Isi satu adegan animasi; kerangka halamannya milik `klipin.animation`."""

    css: str
    html: str
    js: str


@dataclass(frozen=True)
class AnimationInput:
    """Payload `animate_scene`; `previous` + `errors`/`note` diisi saat memperbaiki (K-100)."""

    number: int
    narration: str
    visual: str
    duration_s: float
    colors: tuple[str, str, str, str, str]
    script_text: str
    note: str = ""
    previous: AnimationSource | None = None
    errors: tuple[str, ...] = ()


class AnimatorUnavailable(Exception):
    """LLM pembuat animasi belum dikonfigurasi; pesannya untuk Pengguna."""


class AnimatorError(Exception):
    """Animasi gagal ditulis setelah batas percobaan; `detail` hanya untuk log."""

    def __init__(self, message: str = "Animasi gagal dibuat.", detail: str = "") -> None:
        super().__init__(message)
        self.detail = detail


class SceneAnimator(ABC):
    name: str

    @abstractmethod
    def animate(self, inp: AnimationInput) -> AnimationSource:
        """Tulis satu adegan animasi, atau perbaiki `inp.previous`."""
