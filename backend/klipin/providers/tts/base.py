"""Antarmuka penyedia suara narasi (FR-033, keputusan #99)."""

from abc import ABC, abstractmethod

MSG_NO_KEY = "API key LLM belum diisi di Pengaturan. Suara memakai alamat dan key yang sama."
MSG_PROVIDER = ("Suara hanya tersedia bila penyedia LLM memakai endpoint OpenAI-compatible "
                "seperti 9Router. Ganti penyedianya di Pengaturan.")


class SpeakerUnavailable(Exception):
    """Suara belum bisa dipakai karena Pengaturan; pesannya untuk Pengguna."""


class SpeakerError(Exception):
    """Pembuatan suara gagal setelah batas percobaan; `detail` hanya untuk log."""

    def __init__(self, detail: str) -> None:
        super().__init__(detail)
        self.detail = detail


class Speaker(ABC):
    @abstractmethod
    def speak(self, text: str, voice: str) -> bytes:
        """Audio (format apa pun yang dibaca FFmpeg) dari satu potongan teks."""
