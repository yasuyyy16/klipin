"""Potongan video utama Klip (FR-029). Murni, tanpa I/O.

`clips.segments` = bagian video sumber yang dipakai, dalam urutan tampil di hasil (boleh disusun
ulang, tidak harus urut sumber) dan tanpa tumpang tindih di sumber; ms relatif awal Stream Sumber.
Tiap potongan boleh punya kecepatan (0,5x–2x) dan transisi di ujungnya ke potongan berikutnya.
NULL = satu bagian utuh [start_ms, end_ms]. "Waktu hasil" dihitung setelah bagian yang dibuang
dirapatkan dan kecepatan diterapkan. `clips.start_ms`/`end_ms` = awal paling kecil & akhir
paling besar di sumber.

Bentuk simpan tiap potongan: `[start, end]` (1x tanpa transisi) atau
`[start, end, speed, transition]`.
"""

import itertools
from collections.abc import Sequence
from dataclasses import replace
from typing import Any, Self

MIN_SEGMENT_MS = 200
MAX_SEGMENTS = 50
MIN_SPEED = 0.5
MAX_SPEED = 2.0
TRANSITIONS = ("none", "fade_black", "fade_white")
# panjang transisi: separuh di akhir potongan, separuh di awal potongan berikutnya
TRANSITION_MS = 500


class Piece(tuple):
    """Potongan sumber `(start, end)` beserta `speed` & `transition`.

    Tetap sebuah pasangan agar `a, b = piece` dan perbandingan dengan tuple biasa tetap jalan;
    tuple `(a, b)` biasa dibaca sebagai 1x tanpa transisi (lihat `speed_of`/`transition_of`).
    """

    speed: float
    transition: str

    def __new__(cls, start: int, end: int, speed: float = 1.0, transition: str = "none") -> Self:
        obj = super().__new__(cls, (int(start), int(end)))
        obj.speed = float(speed)
        obj.transition = str(transition)
        return obj

    def __repr__(self) -> str:
        extra = "" if self.speed == 1 and self.transition == "none" else (
            f", speed={self.speed:g}, transition={self.transition!r}")
        return f"Piece({self[0]}, {self[1]}{extra})"


Part = tuple[int, int]


def speed_of(part: Part) -> float:
    return float(getattr(part, "speed", 1.0))


def transition_of(part: Part) -> str:
    return str(getattr(part, "transition", "none"))


def piece(part: Part, start: int | None = None, end: int | None = None,
          transition: str | None = None) -> Piece:
    """Salin potongan dengan awal/akhir/transisi baru, kecepatan tetap."""
    return Piece(part[0] if start is None else start, part[1] if end is None else end,
                 speed_of(part), transition_of(part) if transition is None else transition)


def out_len(part: Part) -> int:
    """Lama potongan di hasil (ms) setelah kecepatan diterapkan."""
    return round((part[1] - part[0]) / speed_of(part))


def of(start_ms: int, end_ms: int, segments: Any) -> list[Piece]:
    if not segments:
        return [Piece(start_ms, end_ms)]
    return [Piece(*item) for item in segments]


def stored(parts: Sequence[Part]) -> list[list[Any]] | None:
    """Bentuk kolom `clips.segments`; satu bagian utuh 1x tanpa transisi disimpan sebagai NULL."""
    plain = all(speed_of(p) == 1 and transition_of(p) == "none" for p in parts)
    if len(parts) == 1 and plain:
        return None
    return [[p[0], p[1]] if speed_of(p) == 1 and transition_of(p) == "none"
            else [p[0], p[1], speed_of(p), transition_of(p)] for p in parts]


def key(parts: Sequence[Part]) -> list[tuple[int, int, float, str]]:
    """Bentuk lengkap untuk perbandingan (tuple biasa tidak membandingkan kecepatan/transisi)."""
    return [(p[0], p[1], speed_of(p), transition_of(p)) for p in parts]


def total_ms(parts: Sequence[Part]) -> int:
    return sum(out_len(p) for p in parts)


def bounds(parts: Sequence[Part]) -> Part:
    """(awal paling kecil, akhir paling besar) di sumber, apa pun urutan potongannya."""
    return min(a for a, _ in parts), max(b for _, b in parts)


def check(parts: Sequence[Part]) -> str | None:
    if not 1 <= len(parts) <= MAX_SEGMENTS:
        return f"Video utama harus berisi 1–{MAX_SEGMENTS} potongan."
    if any(b - a < MIN_SEGMENT_MS for a, b in parts):
        return "Potongan video terlalu pendek (minimal 0,2 detik)."
    if any(not MIN_SPEED <= speed_of(p) <= MAX_SPEED for p in parts):
        return "Kecepatan potongan harus 0,5x–2x."
    if any(transition_of(p) not in TRANSITIONS for p in parts):
        return "Jenis transisi tidak dikenal."
    by_source = sorted((a, b) for a, b in parts)
    if any(later[0] < earlier[1] for earlier, later in itertools.pairwise(by_source)):
        return "Potongan video tidak boleh memakai bagian video sumber yang sama dua kali."
    return None


def merge(parts: Sequence[Part]) -> list[Piece]:
    """Gabungkan potongan bersebelahan yang bersambung di sumber dengan kecepatan sama dan tanpa
    transisi di sambungannya (hasil "Potong" saja)."""
    out: list[Piece] = []
    for p in parts:
        prev = out[-1] if out else None
        if (prev is not None and p[0] == prev[1] and speed_of(p) == speed_of(prev)
                and transition_of(prev) == "none"):
            out[-1] = piece(prev, end=p[1], transition=transition_of(p))
        else:
            out.append(piece(p))
    return out


def refit(parts: Sequence[Part], start_ms: int, end_ms: int) -> list[Piece]:
    """Awal/akhir Klip diubah lewat trim: bagian di luar rentang dibuang, ujung luar mengikuti.

    Yang dilebarkan adalah potongan yang memuat awal/akhir sumber lama, di mana pun urutannya.
    """
    old_start, old_end = bounds(parts)
    kept: list[Piece] = []
    for p in parts:
        a, b = max(p[0], start_ms), min(p[1], end_ms)
        if b - a < MIN_SEGMENT_MS:
            continue
        if p[0] == old_start and start_ms < old_start:
            a = start_ms
        if p[1] == old_end and end_ms > old_end:
            b = end_ms
        kept.append(piece(p, a, b))
    return kept or [Piece(start_ms, end_ms)]


def to_output(parts: Sequence[Part], source_ms: int) -> int:
    """Waktu sumber → waktu hasil. Waktu di bagian terbuang menempel ke awal potongan yang
    menyusul di sumber (atau ke akhir hasil bila tidak ada)."""
    done = 0
    after: tuple[int, int] | None = None  # (awal sumber, posisi hasil) potongan berikutnya
    for p in parts:
        a, b = p
        if a <= source_ms <= b:
            return done + round((source_ms - a) / speed_of(p))
        if source_ms < a and (after is None or a < after[0]):
            after = (a, done)
        done += out_len(p)
    return done if after is None else after[1]


def window(parts: Sequence[Part], from_ms: int, to_ms: int) -> list[Piece]:
    """Potongan sumber yang mengisi rentang waktu hasil [from_ms, to_ms).

    Transisi hanya ikut bila ujung potongan masih di dalam jendela.
    """
    out: list[Piece] = []
    done = 0
    for p in parts:
        length = out_len(p)
        lo, hi = max(from_ms, done), min(to_ms, done + length)
        if hi > lo:
            speed = speed_of(p)
            start = p[0] + round((lo - done) * speed)
            end = p[1] if hi == done + length else p[0] + round((hi - done) * speed)
            out.append(piece(p, start, end,
                             transition=transition_of(p) if hi == done + length else "none"))
        done += length
    return out


def piece_index(parts: Sequence[Part], source_ms: int) -> int:
    """Indeks potongan yang memuat `source_ms` ([a, b)), atau -1 di bagian terbuang."""
    return next((i for i, (a, b) in enumerate(parts) if a <= source_ms < b), -1)


def remap_lines(lines: Sequence[Any], parts: Sequence[Part]) -> list[Any]:
    """Baris subtitle (waktu sumber) → waktu hasil mulai 0. Kata di bagian terbuang hilang.

    Baris yang melintasi sambungan dipecah per potongan, karena potongan yang disusun ulang bisa
    menaruh kedua bagiannya berjauhan di hasil. Urutan keluaran mengikuti waktu hasil.
    """
    out = []
    for line in lines:
        words = list(line.words)
        if not words:
            idx = piece_index(parts, (line.start_ms + line.end_ms) // 2)
            if idx < 0:
                continue
            a, b = parts[idx]
            start = to_output(parts, max(line.start_ms, a))
            end = to_output(parts, min(line.end_ms, b))
            if end > start:
                out.append(replace(line, start_ms=start, end_ms=end))
            continue
        groups: dict[int, list[Any]] = {}
        for w in words:
            idx = piece_index(parts, (w.start_ms + w.end_ms) // 2)
            if idx >= 0:
                groups.setdefault(idx, []).append(w)
        for idx, kept in groups.items():
            a, b = parts[idx]
            moved = [replace(w, start_ms=to_output(parts, max(w.start_ms, a)),
                             end_ms=to_output(parts, min(w.end_ms, b))) for w in kept]
            whole = len(kept) == len(words)
            text = line.text if whole else " ".join(w.text for w in kept)
            start = to_output(parts, max(line.start_ms if whole else kept[0].start_ms, a))
            end = to_output(parts, min(line.end_ms if whole else kept[-1].end_ms, b))
            if end > start:
                out.append(replace(line, text=text, start_ms=start, end_ms=end, words=moved))
    out.sort(key=lambda ln: ln.start_ms)
    return out
