"""Suara palsu untuk tes: nada 60 ms per huruf, gagal bila teks memuat `[gagal]`."""

import io
import math
import struct
import wave

from klipin.providers.tts.base import Speaker, SpeakerError

RATE = 16_000
MS_PER_CHAR = 60


class FakeSpeaker(Speaker):
    def speak(self, text: str, voice: str) -> bytes:
        if "[gagal]" in text:
            raise SpeakerError("HTTP 502: suara palsu gagal")
        count = RATE * MS_PER_CHAR * len(text) // 1000
        # nada, bukan hening: hening akan dipangkas habis saat disimpan
        frames = b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 220 * i / RATE)))
                          for i in range(count))
        out = io.BytesIO()
        with wave.open(out, "wb") as wav:
            wav.setnchannels(1)
            wav.setsampwidth(2)
            wav.setframerate(RATE)
            wav.writeframes(frames)
        return out.getvalue()
