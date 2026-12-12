"""Job `transcribe` (FR-005, INT-04): audio → potongan → penyedia → Segmen & Kata Transkrip.

- Potongan 10 menit, tumpang tindih 2 detik: potongan i = [b_i, b_i + 10 mnt + 2 dtk],
  b_i = awal + i × 10 mnt. Satu baris `transcription_chunks` per potongan; status `done`
  adalah checkpoint (coba ulang tidak mengirim ulang potongan yang sudah selesai).
- Penjahitan: batas antar potongan = titik tengah zona tumpang tindih (b_i + 1 dtk). Kata
  dengan `start_ms` ≥ batas diambil dari potongan berikutnya, selain itu dari sebelumnya.
- Bahasa: dideteksi penyedia pada potongan pertama yang berisi kata, lalu dipakai eksplisit.
- Pembicara: label lokal per potongan → S1, S2, … dengan mencocokkan kata di zona tumpang
  tindih terhadap kata tersimpan; yang tidak cocok mendapat label baru.
- Retry 429/5xx/timeout: 3× dengan backoff 2/4/8 detik + jitter; hanya potongan itu.
- `scope_start_ms`/`scope_end_ms` membatasi rentang (Penanda Live); `checkpoint.range` berisi
  rentang pilihan Pengguna saat konfirmasi pemakaian (FR-022) dan tetap dianggap Job seluruh stream.
"""

import random
import re
import subprocess
from collections import Counter, defaultdict
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import Connection, Engine, text

from klipin.db.models import utcnow
from klipin.media import probe
from klipin.providers.transcriber import (
    AudioChunk,
    Transcriber,
    TranscriberError,
    TranscriberTransientError,
    TranscriptionResult,
    get_transcriber,
)
from klipin.worker.context import JobContext
from klipin.worker.handlers import register
from klipin.worker.handlers.download import stream_dir
from klipin.worker.process import JobCancelled

CHUNK_MS = 600_000
OVERLAP_MS = 2_000
BACKOFF_S = (2.0, 4.0, 8.0)
JITTER_S = 0.5
MATCH_TOLERANCE_MS = 300
SEGMENT_FILE_RE = re.compile(r"^[0-9]{6}\.ts$")
MSG_NO_SOURCE = "Video sumber tidak tersedia, transkripsi tidak bisa dilakukan."
MSG_EXTRACT = "Gagal mengekstrak audio dari video sumber."


@dataclass(frozen=True)
class PlannedChunk:
    index: int
    start_ms: int
    end_ms: int
    own_start: int  # kata dengan start_ms di [own_start, own_end) milik potongan ini
    own_end: int


def plan_chunks(start_ms: int, end_ms: int) -> list[PlannedChunk]:
    bounds: list[tuple[int, int]] = []
    b = start_ms
    while True:
        end = min(b + CHUNK_MS + OVERLAP_MS, end_ms)
        bounds.append((b, end))
        if end >= end_ms:
            break
        b += CHUNK_MS
    half = OVERLAP_MS // 2
    plan = []
    for i, (s, e) in enumerate(bounds):
        own_start = start_ms if i == 0 else s + half
        own_end = bounds[i + 1][0] + half if i + 1 < len(bounds) else end_ms + 1
        plan.append(PlannedChunk(i, s, e, own_start, own_end))
    return plan


def _merge_intervals(intervals: list[tuple[int, int]]) -> list[tuple[int, int]]:
    if not intervals:
        return []
    ordered = sorted(intervals)
    merged = [ordered[0]]
    for s, e in ordered[1:]:
        ps, pe = merged[-1]
        if s <= pe:
            merged[-1] = (ps, max(pe, e))
        else:
            merged.append((s, e))
    return merged


def plan_uncovered_chunks(
    start_ms: int,
    end_ms: int,
    done_ranges: list[tuple[int, int]],
) -> list[PlannedChunk]:
    """Rencanakan potongan hanya untuk rentang yang belum berstatus `done`."""
    if end_ms <= start_ms:
        return []
    base_plan = plan_chunks(start_ms, end_ms)
    base_set = {(pc.start_ms, pc.end_ms) for pc in base_plan}
    raw_overlapping = [(a, b) for a, b in done_ranges if b > start_ms and a < end_ms]
    # Coba ulang Job yang sama (semua potongan done berasal dari rencana dasar) -> lewati lewat _ensure_chunks.
    if not raw_overlapping or all(r in base_set for r in raw_overlapping):
        return base_plan

    half = OVERLAP_MS // 2
    norm_covered: list[tuple[int, int]] = []
    for a, b in raw_overlapping:
        eff_end = b - half if (b - a) == CHUNK_MS + OVERLAP_MS and b < end_ms else b
        ca, cb = max(start_ms, a), min(end_ms, eff_end)
        if cb > ca:
            norm_covered.append((ca, cb))
    covered = _merge_intervals(norm_covered)

    uncovered: list[tuple[int, int, bool]] = []
    cursor = start_ms
    for cs, ce in covered:
        if cursor < cs:
            uncovered.append((cursor, cs, True))
        cursor = max(cursor, ce)
    if cursor < end_ms:
        uncovered.append((cursor, end_ms, False))

    result: list[PlannedChunk] = []
    for us, ue, abuts_right in uncovered:
        sub_plan = plan_chunks(us, ue)
        for j, pc in enumerate(sub_plan):
            own_end = ue if (abuts_right and j == len(sub_plan) - 1) else pc.own_end
            result.append(
                PlannedChunk(
                    index=len(result),
                    start_ms=pc.start_ms,
                    end_ms=pc.end_ms,
                    own_start=pc.own_start,
                    own_end=own_end,
                )
            )
    return result


def _ensure_chunks(engine: Engine, stream_id: int, plan: list[PlannedChunk]) -> dict[int, dict]:
    with engine.begin() as conn:
        for pc in plan:
            conn.execute(text(
                "INSERT INTO transcription_chunks (source_stream_id, chunk_index, start_ms, end_ms)"
                " VALUES (:s, :i, :a, :b) ON CONFLICT (source_stream_id, start_ms) DO UPDATE SET "
                "chunk_index = excluded.chunk_index, end_ms = excluded.end_ms, updated_at = :now "
                "WHERE transcription_chunks.status <> 'done'"),
                {"s": stream_id, "i": pc.index, "a": pc.start_ms, "b": pc.end_ms, "now": utcnow()})
        rows = conn.execute(text(
            "SELECT id, start_ms, status FROM transcription_chunks WHERE source_stream_id = :s"),
            {"s": stream_id}).mappings().all()
    return {r["start_ms"]: dict(r) for r in rows}


def write_concat_list(path: Path, segments: list[Path]) -> None:
    """Daftar input demuxer `concat` FFmpeg untuk segmen live."""
    path.write_text("".join(
        "file '" + seg.resolve().as_posix().replace("'", "'\\''") + "'\n" for seg in segments
    ), encoding="utf-8")


def resolve_live_segments(stream_id: int) -> list[Path]:
    seg_dir = stream_dir(stream_id) / "segments"
    if not seg_dir.is_dir():
        return []
    return sorted(
        p for p in seg_dir.iterdir() if p.is_file() and SEGMENT_FILE_RE.match(p.name)
    )


def _extract(ctx: JobContext, video: Path, pc: PlannedChunk, audio_dir: Path) -> Path:
    audio_dir.mkdir(parents=True, exist_ok=True)
    out = audio_dir / f"chunk_{pc.start_ms:010d}.flac"
    err_log = audio_dir / "ffmpeg.log"
    with err_log.open("wb") as err:
        code = ctx.run([probe.ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y",
                        "-ss", f"{pc.start_ms / 1000:.3f}", "-t",
                        f"{(pc.end_ms - pc.start_ms) / 1000:.3f}", "-i", str(video),
                        "-vn", "-ac", "1", "-ar", "16000", "-c:a", "flac", str(out)],
                       stdout=subprocess.DEVNULL, stderr=err)
    if code != 0 or not out.is_file():
        ctx.log(f"ffmpeg: {err_log.read_text(errors='replace')[-500:]}")
        raise RuntimeError(MSG_EXTRACT)
    return out


def _extract_from_segments(
    ctx: JobContext, segments: list[Path], pc: PlannedChunk, audio_dir: Path,
) -> Path:
    audio_dir.mkdir(parents=True, exist_ok=True)
    out = audio_dir / f"chunk_{pc.start_ms:010d}.flac"
    err_log = audio_dir / "ffmpeg.log"
    concat_file = audio_dir / f"_concat_{ctx.id}_{pc.start_ms}_{pc.end_ms}.txt"
    write_concat_list(concat_file, segments)
    try:
        with err_log.open("wb") as err:
            code = ctx.run(
                [
                    probe.ffmpeg_bin(),
                    "-hide_banner",
                    "-loglevel",
                    "error",
                    "-y",
                    "-f",
                    "concat",
                    "-safe",
                    "0",
                    "-i",
                    str(concat_file),
                    "-ss",
                    f"{pc.start_ms / 1000:.3f}",
                    "-t",
                    f"{(pc.end_ms - pc.start_ms) / 1000:.3f}",
                    "-vn",
                    "-ac",
                    "1",
                    "-ar",
                    "16000",
                    "-c:a",
                    "flac",
                    str(out),
                ],
                stdout=subprocess.DEVNULL,
                stderr=err,
            )
    finally:
        concat_file.unlink(missing_ok=True)
    if code != 0 or not out.is_file():
        ctx.log(f"ffmpeg: {err_log.read_text(errors='replace')[-500:]}")
        raise RuntimeError(MSG_EXTRACT)
    return out


def _write_fake_silence(ctx: JobContext, pc: PlannedChunk, audio_dir: Path) -> Path:
    """Flac singkat untuk uji sintetis saat FakeTranscriber aktif tanpa file media di disk."""
    audio_dir.mkdir(parents=True, exist_ok=True)
    out = audio_dir / f"chunk_{pc.start_ms:010d}.flac"
    err_log = audio_dir / "ffmpeg.log"
    with err_log.open("wb") as err:
        code = ctx.run(
            [
                probe.ffmpeg_bin(),
                "-hide_banner",
                "-loglevel",
                "error",
                "-y",
                "-f",
                "lavfi",
                "-i",
                "anullsrc=r=16000:cl=mono",
                "-t",
                "0.1",
                "-c:a",
                "flac",
                str(out),
            ],
            stdout=subprocess.DEVNULL,
            stderr=err,
        )
    if code != 0 or not out.is_file():
        ctx.log(f"ffmpeg: {err_log.read_text(errors='replace')[-500:]}")
        raise RuntimeError(MSG_EXTRACT)
    return out


def _set_chunk(engine: Engine, chunk_id: int, **cols) -> None:
    sets = ", ".join(f"{k} = :{k}" for k in cols)
    with engine.begin() as conn:
        conn.execute(text(f"UPDATE transcription_chunks SET {sets}, updated_at = :now "
                          "WHERE id = :id"), {**cols, "now": utcnow(), "id": chunk_id})


def _send(ctx: JobContext, transcriber: Transcriber, chunk: AudioChunk,
          chunk_id: int) -> TranscriptionResult:
    for attempt in range(len(BACKOFF_S) + 1):
        with ctx.engine.begin() as conn:
            conn.execute(text("UPDATE transcription_chunks SET attempts = attempts + 1 "
                              "WHERE id = :id"), {"id": chunk_id})
        try:
            return transcriber.transcribe(chunk, should_cancel=ctx.cancel_event.is_set)
        except TranscriberTransientError as e:
            if attempt == len(BACKOFF_S):
                ctx.log(f"potongan {chunk.index + 1}: {e.detail}; batas percobaan habis")
                _set_chunk(ctx.engine, chunk_id, status="failed")
                raise
            delay = BACKOFF_S[attempt] + random.uniform(0, JITTER_S if BACKOFF_S[attempt] else 0)
            ctx.log(f"potongan {chunk.index + 1}: {e.detail}; coba lagi dalam {delay:.1f} dtk")
            if ctx.cancel_event.wait(delay):
                raise JobCancelled from None
        except TranscriberError as e:
            ctx.log(f"potongan {chunk.index + 1}: {getattr(e, 'detail', '') or e}")
            _set_chunk(ctx.engine, chunk_id, status="failed")
            raise
    raise AssertionError("tidak tercapai")


def _speaker_map(conn: Connection, stream_id: int, chunk_id: int, pc: PlannedChunk,
                 words: list[tuple[int, str, str | None]]) -> dict[str, str]:
    """Label lokal → S1/S2/… lewat kata yang sama di zona tumpang tindih (±300 ms)."""
    stored = conn.execute(text(
        "SELECT w.start_ms, lower(w.word), s.speaker FROM transcript_words w "
        "JOIN transcript_segments s ON s.id = w.segment_id WHERE w.source_stream_id = :s "
        "AND s.chunk_id <> :c AND s.speaker IS NOT NULL AND w.start_ms >= :lo AND w.start_ms < :hi"),
        {"s": stream_id, "c": chunk_id, "lo": pc.start_ms - MATCH_TOLERANCE_MS,
         "hi": pc.start_ms + OVERLAP_MS + MATCH_TOLERANCE_MS}).all()
    votes: dict[str, Counter] = defaultdict(Counter)
    for start, word, local in words:
        if local is None or start >= pc.start_ms + OVERLAP_MS:
            continue
        for s_start, s_word, s_speaker in stored:
            if s_word == word.lower() and abs(s_start - start) <= MATCH_TOLERANCE_MS:
                votes[local][s_speaker] += 1
    mapping = {local: c.most_common(1)[0][0] for local, c in votes.items()}

    used = conn.execute(text(
        "SELECT DISTINCT speaker FROM transcript_segments WHERE source_stream_id = :s "
        "AND chunk_id <> :c AND speaker LIKE 'S%'"), {"s": stream_id, "c": chunk_id}).scalars()
    n = max((int(s[1:]) for s in used if s[1:].isdigit()), default=0)
    for _, _, local in words:
        if local is not None and local not in mapping:
            n += 1
            mapping[local] = f"S{n}"
    return mapping


def _store(engine: Engine, stream_id: int, chunk_id: int, pc: PlannedChunk,
           result: TranscriptionResult, provider: str, audio: Path) -> int:
    """Simpan kata milik potongan ini (setelah dijahit) dalam satu transaksi."""
    raw_utterances = []
    for u in result.utterances:
        kept = [w for w in u.words if pc.own_start <= w.start_ms + pc.start_ms < pc.own_end]
        if kept:
            raw_utterances.append((u, kept))
    all_words = [(w.start_ms + pc.start_ms, w.word, w.speaker or u.speaker)
                 for u in result.utterances for w in u.words]
    count = 0
    with engine.begin() as conn:
        conn.execute(text("DELETE FROM transcript_segments WHERE chunk_id = :c"), {"c": chunk_id})
        existing_starts = set(conn.execute(text(
            "SELECT w.start_ms FROM transcript_words w "
            "JOIN transcript_segments s ON s.id = w.segment_id "
            "WHERE w.source_stream_id = :s AND s.chunk_id <> :c "
            "AND w.start_ms >= :lo AND w.start_ms < :hi"),
            {"s": stream_id, "c": chunk_id, "lo": pc.own_start, "hi": pc.own_end}).scalars())
        mapping = _speaker_map(conn, stream_id, chunk_id, pc, all_words)
        for u, raw_kept in raw_utterances:
            # penyedia kadang mengirim kata tidak urut waktu dalam satu ucapan
            kept = sorted((w for w in raw_kept if w.start_ms + pc.start_ms not in existing_starts),
                          key=lambda w: w.start_ms)
            if not kept:
                continue
            local = u.speaker or kept[0].speaker
            seg_start = max(0, kept[0].start_ms + pc.start_ms)
            seg_end = max(seg_start, max(w.end_ms for w in kept) + pc.start_ms)
            seg_id = conn.execute(text(
                "INSERT INTO transcript_segments (source_stream_id, chunk_id, start_ms, end_ms, "
                "speaker, language, text) VALUES (:s, :c, :a, :b, :sp, :l, :t) RETURNING id"),
                {"s": stream_id, "c": chunk_id, "a": seg_start, "b": seg_end,
                 "sp": mapping.get(local) if local is not None else None,
                 "l": result.language, "t": " ".join(w.word for w in kept)}).scalar()
            conn.execute(text(
                "INSERT INTO transcript_words (source_stream_id, segment_id, start_ms, end_ms, "
                "word, confidence) VALUES (:s, :g, :a, :b, :w, :c)"),
                [{"s": stream_id, "g": seg_id, "a": max(0, w.start_ms + pc.start_ms),
                  "b": max(0, w.start_ms + pc.start_ms, w.end_ms + pc.start_ms), "w": w.word,
                  "c": None if w.confidence is None else min(1.0, max(0.0, w.confidence))}
                 for w in kept])
            count += len(kept)
        conn.execute(text(
            "UPDATE transcription_chunks SET status = 'done', provider = :p, audio_path = :a, "
            "updated_at = :now WHERE id = :id"),
            {"p": provider, "a": str(audio), "now": utcnow(), "id": chunk_id})
    return count


def run(ctx: JobContext, *,
        transcriber_factory: Callable[[Engine], Transcriber] | None = None) -> None:
    stream_id = ctx.source_stream_id
    # API key dicek dulu: tanpa key tidak ada audio yang diekstrak/dikirim (TC-014).
    transcriber = (transcriber_factory or get_transcriber)(ctx.engine)
    with ctx.engine.connect() as conn:
        video, duration, language, deleted, stream_status = conn.execute(text(
            "SELECT video_path, duration_ms, detected_language, source_deleted_at, status "
            "FROM source_streams WHERE id = :s"), {"s": stream_id}).one()
    if deleted:
        raise RuntimeError(MSG_NO_SOURCE)
    video_path = Path(video) if video and Path(video).is_file() else None
    live_segments = resolve_live_segments(stream_id) if video_path is None else []
    fake_no_media = (
        video_path is None
        and not live_segments
        and stream_status == "recording"
        and transcriber.name == "fake"
        and bool(duration or ctx.scope_end_ms)
    )
    if video_path is None and not live_segments and not fake_no_media:
        raise RuntimeError(MSG_NO_SOURCE)
    total = (duration or probe.duration_ms(video_path)) if video_path is not None else (
        duration or ctx.scope_end_ms or 0
    )
    # Rentang: scope Job (Penanda Live/klip), daftar rentang kandidat, atau rentang pilihan FR-022.
    chosen = ctx.checkpoint.get("range") or {}
    raw_ranges = ctx.checkpoint.get("ranges")
    with ctx.engine.connect() as conn:
        done_ranges = [
            (int(r[0]), int(r[1]))
            for r in conn.execute(
                text(
                    "SELECT start_ms, end_ms FROM transcription_chunks "
                    "WHERE source_stream_id = :s AND status = 'done' ORDER BY start_ms ASC"
                ),
                {"s": stream_id},
            ).all()
        ]
    range_mode = False
    if ctx.scope_start_ms is None and isinstance(raw_ranges, list):
        range_mode = True
        r_lo = max(0, int(chosen["start_ms"])) if "start_ms" in chosen else 0
        r_hi = min(total, int(chosen["end_ms"])) if "end_ms" in chosen else total
        intervals: list[tuple[int, int]] = []
        for item in raw_ranges:
            if isinstance(item, (list, tuple)) and len(item) == 2:
                a = max(r_lo, int(item[0]))
                b = min(r_hi, int(item[1]))
                if b > a:
                    intervals.append((a, b))
        if not intervals and "start_ms" in chosen and "end_ms" in chosen and r_hi > r_lo:
            intervals = [(r_lo, r_hi)]
        merged_intervals = _merge_intervals(intervals)
        plan: list[PlannedChunk] = []
        for s_ms, e_ms in merged_intervals:
            for pc in plan_uncovered_chunks(s_ms, e_ms, done_ranges):
                plan.append(
                    PlannedChunk(
                        index=len(plan),
                        start_ms=pc.start_ms,
                        end_ms=pc.end_ms,
                        own_start=pc.own_start,
                        own_end=pc.own_end,
                    )
                )
    else:
        scope_start = ctx.scope_start_ms if ctx.scope_start_ms is not None else chosen.get("start_ms")
        scope_end = ctx.scope_end_ms if ctx.scope_end_ms is not None else chosen.get("end_ms")
        start = max(0, int(scope_start) if scope_start is not None else 0)
        end = min(int(scope_end), total) if scope_end is not None else total
        plan = plan_uncovered_chunks(start, end, done_ranges)
    if not plan:
        ctx.progress(100, "Selesai")
        return
    rows = _ensure_chunks(ctx.engine, stream_id, plan)
    audio_dir = stream_dir(stream_id) / "audio"

    done = sum(rows[pc.start_ms]["status"] == "done" for pc in plan)
    if done:
        ctx.log(f"{done}/{len(plan)} potongan sudah selesai, dilewati")
    for pc in plan:
        row = rows[pc.start_ms]
        if row["status"] == "done":
            continue
        label = f"kandidat {pc.index + 1}/{len(plan)}" if range_mode else f"potongan {pc.index + 1}/{len(plan)}"
        ctx.progress(pc.index * 100 // len(plan), f"Mengekstrak audio {label}")
        if video_path is not None:
            audio = _extract(ctx, video_path, pc, audio_dir)
        elif live_segments:
            audio = _extract_from_segments(ctx, live_segments, pc, audio_dir)
        else:
            audio = _write_fake_silence(ctx, pc, audio_dir)
        ctx.progress((pc.index * 100 + 30) // len(plan), f"Transkripsi {label}")
        result = _send(ctx, transcriber,
                       AudioChunk(audio, pc.index, pc.start_ms, pc.end_ms, language), row["id"])
        words = _store(ctx.engine, stream_id, row["id"], pc, result, transcriber.name, audio)
        if language is None and words and result.language:
            language = result.language
            with ctx.engine.begin() as conn:
                conn.execute(text("UPDATE source_streams SET detected_language = :l, "
                                  "updated_at = :now WHERE id = :s"),
                             {"l": language, "now": utcnow(), "s": stream_id})
        ctx.log(f"{label}: {words} kata")
        done += 1
        ctx.save_checkpoint({**ctx.checkpoint, "chunks_done": done, "chunks_total": len(plan)})
    ctx.progress(100, "Selesai")


@register("transcribe")
def handle(ctx: JobContext) -> None:
    run(ctx)
