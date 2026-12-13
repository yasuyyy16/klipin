"""Narasi Naskah → potongan untuk penyedia suara dan waktu kata untuk subtitle (FR-033, K-99)."""

import re

from klipin.subtitles.build import SubtitleWord

# Rute edge-tts di 9Router menerima 200 karakter dan menolak 250 (diuji 2026-12-13); "&" yang
# dibaca "dan" menambah panjang, jadi batasnya disisakan sedikit.
MAX_CHARS = 190
_END = re.compile(r"[.!?…]+[\"'”’)\]]*\s+")
_ABBREVIATIONS = {"dr", "drs", "ir", "prof", "no", "jl", "rp", "tgl", "st", "mr", "mrs", "ms", "vs"}
_AND = {"id": "dan", "en": "and"}
PAUSE_WEIGHT = 6  # jeda di koma kira-kira sepanjang enam huruf


def _has_words(text: str) -> bool:
    return any(c.isalnum() for c in text)


def _hard_split(sentence: str, limit: int) -> list[str]:
    """Pecah kalimat panjang di koma, lalu spasi, lalu di tengah kata bila terpaksa."""
    pieces: list[str] = []
    rest = sentence
    while len(rest) > limit:
        window = rest[:limit + 1]
        cut = max(window.rfind(sep) for sep in (", ", "; ", ": ")) + 1
        if cut <= 0:
            cut = window.rfind(" ")
        if cut <= 0:
            cut = limit
        pieces.append(rest[:cut].rstrip())
        rest = rest[cut:].lstrip()
    return [*pieces, rest] if rest else pieces


def split_sentences(text: str, limit: int = MAX_CHARS) -> list[str]:
    """Kalimat narasi berurutan, masing-masing ≤ `limit` karakter dan punya kata."""
    sentences: list[str] = []
    for line in text.splitlines():
        line = " ".join(line.split())
        start = 0
        for m in _END.finditer(line + " "):
            following = line[m.end():m.end() + 1]
            before = line[start:m.start()].rsplit(" ", 1)[-1].lower()
            if following.islower() or (m[0].startswith(". ") and before in _ABBREVIATIONS):
                continue
            sentences.append(line[start:m.end()].strip())
            start = m.end()
        sentences.append(line[start:].strip())
    out: list[str] = []
    for piece in (p for s in sentences if s for p in _hard_split(s, limit)):
        if _has_words(piece):
            out.append(piece)
        elif out and len(out[-1]) + 1 + len(piece) <= limit:
            out[-1] += f" {piece}"
    return out


def spoken(text: str, language: str) -> str:
    """Teks yang dikirim ke penyedia suara; `&` dan `<` ditolak rute edge-tts 9Router."""
    text = text.replace("&", f" {_AND[language]} ").replace("<", " ")
    return " ".join(text.split())


def word_times(sentence: str, start_ms: int, duration_ms: int) -> list[SubtitleWord]:
    """Bagi durasi kalimat ke kata menurut jumlah huruf (penyedia tidak memberi waktu kata)."""
    words = sentence.split()
    weights = [len(w) + 1 + (PAUSE_WEIGHT if w[-1] in ",;:" else 0) for w in words]
    total, done, out = sum(weights), 0, []
    for i, (word, weight) in enumerate(zip(words, weights, strict=True)):
        begin = start_ms + duration_ms * done // total
        done += weight
        out.append(SubtitleWord(i, word, begin, start_ms + duration_ms * done // total))
    return out
