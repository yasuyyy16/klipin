"""Pilih Kandidat Klip `auto` dari jendela berskor (FR-012, BR-004, BR-005, BR-006). Murni, tanpa I/O.

- Rentang: saran LLM (detik relatif awal jendela) bila ada, selain itu batas jendela. Dikoreksi
  (BR-004): dijepit ke jendela ± 15 detik (transkrip yang dibaca LLM, keputusan #103), lalu diperpanjang simetris ke ≥ 15 detik atau dipendekkan ke
  ≤ 90 detik, tetap di dalam [awal, akhir] rentang stream.
- Non-overlap (BR-005): urut skor turun; kandidat ditolak bila tumpang tindih > 5 detik dengan
  kandidat terpilih atau Klip `auto` yang dipertahankan (sudah direview).
- Jumlah (BR-006): min(20, maks(3, ceil(durasi_jam × 5))), hanya skor ≥ ambang (default 40).
- Ambang LLM (BR-006, keputusan #83): jendela yang sudah dinilai LLM wajib Skor LLM ≥
  `llm_min` (default 50), agar Sinyal Audio yang keras tidak menyelamatkan momen yang dinilai
  tidak layak. Jendela tanpa nilai LLM (LLM gagal, skor parsial) tidak terkena aturan ini.
- Ujung Klip (keputusan #102): `tidy` membuang awal/akhir yang sepi dan tidak memotong kalimat.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass

MIN_MS, MAX_MS = 15_000, 90_000
MAX_OVERLAP_MS = 5_000
HOUR_MS = 3_600_000
CONTEXT_MS = 15_000  # transkrip jendela 60 dtk + 15 dtk di kiri-kanan ≈ "±90 detik" (INT-05)
MAX_SILENCE_MS = 5_000  # tanpa ucapan lebih lama dari ini di ujung Klip = sepi
FINISH_MS = 4_000  # kalimat yang terpotong diselesaikan bila sisanya paling lama segini
NEXT_MS = 1_000  # kalimat yang mulai sedekat ini dengan ujung Klip dianggap ikut terpotong
LEAD_MS, TAIL_MS = 300, 800  # napas sebelum kata pertama dan sesudah kata terakhir


@dataclass(frozen=True)
class Scored:
    window_start_ms: int
    window_end_ms: int
    score: int
    partial: bool
    suggested_start_s: float | None = None
    suggested_end_s: float | None = None
    payload: object = None  # data tambahan (sinyal, kategori, judul) untuk pembuat Klip
    llm_score: int | None = None  # None = belum/tidak dinilai LLM


@dataclass(frozen=True)
class Candidate:
    start_ms: int
    end_ms: int
    source: Scored


def max_candidates(duration_ms: int) -> int:
    return min(20, max(3, math.ceil(duration_ms / HOUR_MS * 5)))


def correct_range(s: Scored, bounds: tuple[int, int]) -> tuple[int, int]:
    """Rentang Klip ≥ 15 & ≤ 90 detik di dalam jendela bila mungkin, selalu di dalam `bounds`."""
    lo_b, hi_b = bounds
    w0, w1 = s.window_start_ms, s.window_end_ms
    if s.suggested_start_s is not None and s.suggested_end_s is not None:
        start = w0 + round(s.suggested_start_s * 1000)
        end = w0 + round(s.suggested_end_s * 1000)
        lo, hi = w0 - CONTEXT_MS, w1 + CONTEXT_MS
        start, end = max(lo, min(start, hi)), max(lo, min(end, hi))
        if end <= start:
            start, end = w0, w1
    else:
        start, end = w0, w1
    if end - start > MAX_MS:
        mid = (start + end) // 2
        start, end = mid - MAX_MS // 2, mid + MAX_MS // 2
    if end - start < MIN_MS:
        w0, w1 = min(w0, start), max(w1, end)  # saran LLM di luar jendela tidak digeser hilang
        need = MIN_MS - (end - start)
        start -= need // 2
        end += need - need // 2
        if w1 - w0 >= MIN_MS:  # jendela cukup panjang: geser masuk ke jendela
            if start < w0:
                end, start = end + (w0 - start), w0
            if end > w1:
                start, end = start - (end - w1), w1
    # geser masuk ke rentang stream tanpa mengubah durasi (kecuali stream lebih pendek)
    if start < lo_b:
        end += lo_b - start
        start = lo_b
    if end > hi_b:
        start -= end - hi_b
        end = hi_b
    return max(lo_b, start), min(hi_b, end)


def tidy(rng: tuple[int, int], speech: Sequence[tuple[int, int]],
         bounds: tuple[int, int]) -> tuple[int, int]:
    """Geser ujung Klip ke batas ucapan. `speech` = (awal, akhir) Segmen Transkrip, urut.

    Rentang tanpa ucapan, atau yang hasilnya melanggar BR-004, dikembalikan apa adanya."""
    lo, hi = bounds
    start, end = rng
    inside = [i for i, (a, b) in enumerate(speech) if b > start and a < end]
    if not inside:
        return rng

    def before(i: int) -> int:
        previous = speech[i - 1][1] if i else lo
        return max(lo, min(speech[i][0], max(previous, speech[i][0] - LEAD_MS)))

    def after(i: int) -> int:
        following = speech[i + 1][0] if i + 1 < len(speech) else hi
        return min(hi, max(speech[i][1], min(following, speech[i][1] + TAIL_MS)))

    first, last = inside[0], inside[-1]
    gap = speech[first][0] - start
    if -FINISH_MS <= gap < 0 or gap > MAX_SILENCE_MS:
        start = before(first)

    last_start, last_end = speech[last]
    following = speech[last + 1] if last + 1 < len(speech) else None
    if last_end > end:
        if last_end - end <= FINISH_MS:
            end = after(last)
        elif end - last_start < NEXT_MS and last > first:
            end = min(end, after(last - 1))
    elif (following and following[0] - end < NEXT_MS and following[1] - end <= FINISH_MS
          and following[0] - last_end <= MAX_SILENCE_MS):
        end = after(last + 1)
    elif end - last_end > MAX_SILENCE_MS:
        end = after(last)

    if end - start < MIN_MS:  # isi kekurangannya dari depan, di awal kalimat bila dekat
        start = max(lo, end - MIN_MS)
        cut = next((i for i, (a, b) in enumerate(speech) if a < start < b), None)
        if cut is not None and start - speech[cut][0] <= FINISH_MS:
            start = before(cut)
        end = min(hi, max(end, start + MIN_MS))
    return (start, end) if MIN_MS <= end - start <= MAX_MS else rng


def overlap(a: tuple[int, int], b: tuple[int, int]) -> int:
    return max(0, min(a[1], b[1]) - max(a[0], b[0]))


def select(scored: Sequence[Scored], bounds: tuple[int, int], duration_ms: int, threshold: int,
           occupied: Sequence[tuple[int, int]] = (), llm_min: int | None = None,
           speech: Sequence[tuple[int, int]] = ()) -> list[Candidate]:
    """Kandidat urut skor turun (seri: lebih awal dulu)."""
    taken: list[tuple[int, int]] = list(occupied)
    out: list[Candidate] = []
    limit = max_candidates(duration_ms)
    for s in sorted(scored, key=lambda s: (-s.score, s.window_start_ms)):
        if len(out) >= limit or s.score < threshold:
            break
        if llm_min is not None and s.llm_score is not None and s.llm_score < llm_min:
            continue
        rng = tidy(correct_range(s, bounds), speech, bounds)
        if rng[1] - rng[0] < MIN_MS:  # stream lebih pendek dari 15 detik
            continue
        if all(overlap(rng, t) <= MAX_OVERLAP_MS for t in taken):
            taken.append(rng)
            out.append(Candidate(rng[0], rng[1], s))
    return out
