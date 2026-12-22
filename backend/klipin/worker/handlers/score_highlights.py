"""Job `score_highlights` (FR-009 s.d. FR-012): sinyal → pra-seleksi → LLM → Kandidat Klip `auto`.

1. Jendela 60/30 detik di rentang yang ditranskripsi. Bila `highlight_windows` sudah ada
   (hitung ulang/coba ulang), sinyal & pra-seleksi tersimpan dipakai ulang tanpa dekode audio.
2. LLM hanya untuk jendela terpilih yang belum `done` (cache INT-05); hasil disimpan per jendela.
   LLM tidak tersedia → skor parsial dari Audio + Chat (log Job), bukan gagal.
3. Skor tiap jendela dengan bobot Pengaturan (BR-001/BR-002), kandidat dipilih (BR-004–006).
   Mode kandidat dulu: hanya jendela yang dinilai LLM yang jadi kandidat, bila ada.
4. Klip `auto` berstatus `candidate` diganti; Klip yang sudah direview atau diedit, `live_marker`,
   dan `manual` tidak disentuh. Rentang Klip `auto` yang dipertahankan dihindari (BR-005).

Fase `live_block` (FR-013): satu blok rekaman live (`scope_*`). Sinyal Audio dari segmen `.ts`
(baseline 60 dtk sebelum blok), tanpa Sinyal Chat; hanya Kandidat `auto` di rentang blok yang
diganti, dan hanya selama stream masih `recording`.
"""

import json
from collections import Counter
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np
from sqlalchemy import Connection, Engine, text

from klipin import app_settings, layouts, usage
from klipin.clips import clock, defaults
from klipin.db.models import utcnow
from klipin.highlight import audio_signal, candidates, chat_signal, preselect
from klipin.highlight.scoring import Weights, combine
from klipin.providers.llm import HighlightJudge, JudgeUnavailable, get_judge, judge_all
from klipin.providers.llm.base import JudgeResult, WindowInput, failure_message
from klipin.worker.context import JobContext
from klipin.worker.handlers import register
from klipin.worker.handlers.download import stream_dir
from klipin.worker.handlers.transcribe import resolve_live_segments, write_concat_list

MERGE_GAP_MS = 2_000
# LLM menolak sebagian besar jendela teramai, jadi nilai lebih banyak dari batas BR-006 (#104).
JUDGED_PER_CANDIDATE = 3
MSG_NO_SOURCE = "Video sumber tidak tersedia, Sinyal Audio tidak bisa dihitung."
MSG_NO_SEGMENTS = "Segmen live tidak tersedia, Sinyal Audio blok tidak bisa dihitung."
# Semua jalur edit memperbarui `updated_at`, jadi Kandidat yang sudah diedit tidak ikut (#105).
REPLACEABLE = "origin = 'auto' AND status = 'candidate' AND updated_at = created_at"


def select_candidate_ranges(
    windows: Sequence[preselect.Window],
    bounds: tuple[int, int],
    duration_ms: int,
) -> tuple[list[preselect.Window], list[list[int]]]:
    """Pilih jendela non-overlap teratas dari Audio + Chat lalu gabungkan rentangnya (+konteks)."""
    for w in windows:
        w.preselected = False
    if not windows:
        return [], []
    limit = JUDGED_PER_CANDIDATE * candidates.max_candidates(max(1, duration_ms))
    chosen: list[preselect.Window] = []
    for w in sorted(windows, key=lambda item: (-item.pre_score, item.start_ms)):
        if len(chosen) >= limit:
            break
        rng = (w.start_ms, w.end_ms)
        if all(
            candidates.overlap(rng, (c.start_ms, c.end_ms)) <= candidates.MAX_OVERLAP_MS
            for c in chosen
        ):
            w.preselected = True
            chosen.append(w)

    lo_b, hi_b = bounds
    intervals = sorted(
        (max(lo_b, w.start_ms - candidates.CONTEXT_MS), min(hi_b, w.end_ms + candidates.CONTEXT_MS))
        for w in chosen
    )
    merged: list[list[int]] = []
    for s, e in intervals:
        if e <= s:
            continue
        if merged and s <= merged[-1][1] + MERGE_GAP_MS:
            merged[-1][1] = max(merged[-1][1], e)
        else:
            merged.append([s, e])
    return chosen, merged


def _transcribe_checkpoint(conn: Connection, stream_id: int) -> dict:
    """Checkpoint Job `transcribe` seluruh stream terakhir yang sukses."""
    raw = conn.execute(text(
        "SELECT checkpoint FROM jobs WHERE source_stream_id = :s AND job_type = 'transcribe' "
        "AND scope_start_ms IS NULL AND status = 'succeeded' ORDER BY id DESC LIMIT 1"),
        {"s": stream_id}).scalar()
    return json.loads(raw) if raw else {}


def transcribed_range(conn: Connection, stream_id: int, duration_ms: int) -> tuple[int, int]:
    """Rentang Job `transcribe` seluruh stream terakhir yang sukses (rentang konfirmasi FR-022)."""
    chosen = _transcribe_checkpoint(conn, stream_id).get("range") or {}
    start = max(0, int(chosen.get("start_ms", 0)))
    end = min(duration_ms, int(chosen.get("end_ms", duration_ms)))
    return (start, end) if end > start else (0, duration_ms)


def _load_windows(conn: Connection, stream_id: int) -> list[preselect.Window]:
    rows = conn.execute(text(
        "SELECT start_ms, end_ms, audio_signal, chat_signal, preselected FROM highlight_windows "
        "WHERE source_stream_id = :s ORDER BY start_ms"), {"s": stream_id}).all()
    return [preselect.Window(a, b, au, ch, bool(p)) for a, b, au, ch, p in rows]


def _transcript(conn: Connection, stream_id: int, w: preselect.Window) -> list[str]:
    rows = conn.execute(text(
        "SELECT start_ms, speaker, text FROM transcript_segments WHERE source_stream_id = :s "
        "AND end_ms >= :a AND start_ms <= :b ORDER BY start_ms"),
        {"s": stream_id, "a": w.start_ms - candidates.CONTEXT_MS, "b": w.end_ms + candidates.CONTEXT_MS}).all()
    return [f"[{(t - w.start_ms) / 1000:.1f}] {sp or '?'}: {tx}" for t, sp, tx in rows]


def _store_llm(engine: Engine, stream_id: int, w: WindowInput, r: JudgeResult) -> None:
    j = r.judgement
    with engine.begin() as conn:
        conn.execute(text(
            "UPDATE highlight_windows SET llm_status = :st, llm_score = :sc, llm_category = :c, "
            "llm_reason = :re, llm_suggested_start_ms = :a, llm_suggested_end_ms = :b, "
            "llm_suggested_title = :t, updated_at = :now "
            "WHERE source_stream_id = :s AND start_ms = :k"),
            {"st": r.status, "sc": j.score if j else None, "c": j.category if j else None,
             "re": j.reason[:200] if j else None,
             "a": w.start_ms + round(j.suggested_start_s * 1000) if j else None,
             "b": w.start_ms + round(j.suggested_end_s * 1000) if j else None,
             "t": j.title[:100] if j else None, "now": utcnow(), "s": stream_id,
             "k": w.start_ms})


def _judge_unavailable(ctx: JobContext, e: JudgeUnavailable) -> None:
    ctx.log(f"{e} {e.detail}".strip())
    reason = str(e).removesuffix(" Skor memakai Sinyal Audio dan Chat saja.")
    ctx.save_checkpoint({**ctx.checkpoint, "llm_error": reason})


def _judge(ctx: JobContext, windows: list[preselect.Window],
           factory: Callable[[Engine], HighlightJudge]) -> None:
    with ctx.engine.connect() as conn:
        done = {r[0] for r in conn.execute(text(
            "SELECT start_ms FROM highlight_windows WHERE source_stream_id = :s "
            "AND llm_status = 'done'"), {"s": ctx.source_stream_id})}
        language = conn.execute(text("SELECT detected_language FROM source_streams WHERE id = :s"),
                                {"s": ctx.source_stream_id}).scalar()
        todo = [WindowInput(w.start_ms, w.start_ms, w.end_ms, language,
                            _transcript(conn, ctx.source_stream_id, w), w.audio, w.chat)
                for w in windows if w.preselected and w.start_ms not in done]
    ctx.log(f"LLM: {len(todo)} jendela dinilai, {len(done)} dari cache")
    if not todo:
        return
    try:
        judge = factory(ctx.engine)
    except JudgeUnavailable as e:
        _judge_unavailable(ctx, e)
        return
    finished = 0
    failures: Counter[str] = Counter()

    def on_result(w: WindowInput, r: JudgeResult) -> None:
        nonlocal finished
        _store_llm(ctx.engine, ctx.source_stream_id, w, r)
        if r.status != "done":
            failures[failure_message(r.detail)] += 1
        finished += 1
        ctx.progress(20 + finished * 70 // len(todo), f"Menilai jendela {finished}/{len(todo)}")

    try:
        judge_all(judge, todo, should_cancel=ctx.cancel_event.is_set, on_result=on_result)
    except JudgeUnavailable as e:
        _judge_unavailable(ctx, e)
        return
    if failures:
        ctx.log(f"LLM gagal menilai {failures.total()} dari {len(todo)} jendela")
        ctx.save_checkpoint({**ctx.checkpoint, "llm_error": failures.most_common(1)[0][0]})


def _replace_clips(ctx: JobContext, chosen: list[candidates.Candidate], preset: int,
                   style: int, name: str, within: tuple[int, int] | None = None) -> bool:
    with ctx.engine.begin() as conn:
        if within is None:
            conn.execute(text(f"DELETE FROM clips WHERE source_stream_id = :s AND {REPLACEABLE}"),
                         {"s": ctx.source_stream_id})
        else:
            # Blok yang selesai setelah rekaman berhenti tidak boleh menimpa hasil pipeline penuh.
            status = conn.execute(text("SELECT status FROM source_streams WHERE id = :s"),
                                  {"s": ctx.source_stream_id}).scalar()
            if status != "recording":
                return False
            conn.execute(text(f"DELETE FROM clips WHERE source_stream_id = :s AND {REPLACEABLE} "
                              "AND start_ms >= :a AND start_ms < :b"),
                         {"s": ctx.source_stream_id, "a": within[0], "b": within[1]})
        for c in chosen:
            row = c.source.payload
            conn.execute(text(
                "INSERT INTO clips (source_stream_id, origin, status, start_ms, end_ms, score, "
                "score_audio, score_chat, score_llm, score_partial, category, reason, title, "
                "layout_preset_id, subtitle_style_id) VALUES (:s, 'auto', 'candidate', :a, :b, "
                ":score, :au, :ch, :llm, :p, :cat, :re, :t, :preset, :style)"),
                {"s": ctx.source_stream_id, "a": c.start_ms, "b": c.end_ms, "score": c.source.score,
                 "au": row["audio"], "ch": row["chat"], "llm": row["llm"],
                 "p": int(c.source.partial), "cat": row["category"], "re": row["reason"],
                 "t": row["title"] or f"{name} - {clock(c.start_ms)}"[:100],
                 "preset": preset, "style": style})
    return True


def _score_settings(conn: Connection) -> tuple[Weights, int, int | None]:
    weights = Weights.from_setting(app_settings.value(conn, "score_weights"))
    threshold = int(app_settings.value(conn, "score_min_threshold", 40))
    raw_llm_min = app_settings.value(conn, "score_llm_min", 50)  # JSON null = aturan mati
    return weights, threshold, None if raw_llm_min is None else int(raw_llm_min)


def _block_audio(ctx: JobContext, segments: list[Path], lo: int, hi: int) -> np.ndarray:
    """Sinyal Audio per detik (indeks dari awal stream) untuk [lo, hi) dari segmen live."""
    base = max(0, lo - audio_signal.BASELINE_S * 1000)
    audio_dir = stream_dir(ctx.source_stream_id) / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)
    concat = audio_dir / f"_loudness_{ctx.id}.txt"
    write_concat_list(concat, segments)
    try:
        loud = audio_signal.loudness_db_per_second(
            concat, start_ms=base, end_ms=hi, input_args=("-f", "concat", "-safe", "0"),
            should_cancel=ctx.cancel_event.is_set)
    finally:
        concat.unlink(missing_ok=True)
    return np.concatenate((np.zeros(base // 1000), audio_signal.spike_signal(loud)))


def _run_live_block(ctx: JobContext, judge_factory: Callable[[Engine], HighlightJudge]) -> int:
    sid, lo, hi = ctx.source_stream_id, int(ctx.scope_start_ms), int(ctx.scope_end_ms)
    with ctx.engine.connect() as conn:
        status = conn.execute(text("SELECT status FROM source_streams WHERE id = :s"),
                              {"s": sid}).scalar()
    if status != "recording":
        ctx.log("Rekaman sudah berhenti: blok ini dinilai oleh pipeline penuh")
        ctx.progress(100, "Selesai")
        return 0
    segments = resolve_live_segments(sid)
    if not segments:
        raise RuntimeError(MSG_NO_SEGMENTS)
    with ctx.engine.connect() as conn:
        weights, threshold, llm_min = _score_settings(conn)
    ctx.progress(5, "Menghitung Sinyal Audio blok")
    audio = _block_audio(ctx, segments, lo, hi)
    # Hanya jendela 60 dtk penuh: grid sama dengan pipeline penuh sehingga cache LLM terpakai.
    windows = [w for w in preselect.build_windows(lo, hi, audio, None)
               if w.end_ms - w.start_ms == preselect.WINDOW_MS]
    preselect.preselect(windows, hi - lo, seed=sid)
    with ctx.engine.begin() as conn:
        preselect.store(conn, sid, windows, prune=False)
    ctx.log(f"Blok {clock(lo)}–{clock(hi)}: {len(windows)} jendela, "
            f"{sum(w.preselected for w in windows)} lolos pra-seleksi")
    ctx.progress(20, "Menilai jendela dengan LLM")
    _judge(ctx, windows, judge_factory)
    return _finish_candidates(ctx, (lo, hi), weights, threshold, llm_min, within=(lo, hi))


def _finish_candidates(ctx: JobContext, bounds: tuple[int, int], weights: Weights, threshold: int,
                       llm_min: int | None, *, within: tuple[int, int] | None = None) -> int:
    sid = ctx.source_stream_id
    ctx.progress(92, "Memilih Kandidat Klip")
    lo, hi = within or (0, 0)
    with ctx.engine.connect() as conn:
        rows = conn.execute(text(
            "SELECT start_ms, end_ms, audio_signal, chat_signal, llm_status, llm_score, "
            "llm_category, llm_reason, llm_suggested_start_ms, llm_suggested_end_ms, "
            "llm_suggested_title FROM highlight_windows WHERE source_stream_id = :s"
            + ("" if within is None else " AND start_ms >= :lo AND end_ms <= :hi")),
            {"s": sid, "lo": lo, "hi": hi}).all()
        occupied = [tuple(r) for r in conn.execute(text(
            "SELECT start_ms, end_ms FROM clips WHERE source_stream_id = :s AND origin = 'auto' "
            f"AND NOT ({REPLACEABLE})"), {"s": sid})]
        speech = [tuple(r) for r in conn.execute(text(
            "SELECT start_ms, end_ms FROM transcript_segments WHERE source_stream_id = :s "
            "ORDER BY start_ms, id"), {"s": sid})]
        preset, style, name = defaults(conn, sid)
        # Blok live hanya menilai jendela terpilih dengan LLM, sama seperti mode kandidat dulu.
        candidates_only = within is not None or "ranges" in _transcribe_checkpoint(conn, sid)
    # Mode kandidat dulu (#68): skor parsial jendela tanpa LLM tidak boleh mengungguli jendela
    # yang dinilai. Bila LLM gagal total, semua jendela tetap dipakai (BR-002).
    if candidates_only:
        rows = [r for r in rows if r.llm_status == "done"] or rows
    scored = []
    for a, b, au, ch, st, llm, cat, reason, sa, sb, title in rows:
        done = st == "done"
        score = combine(au, ch, llm if done else None, weights)
        scored.append(candidates.Scored(
            a, b, score.value, score.partial,
            (sa - a) / 1000 if done and sa is not None else None,
            (sb - a) / 1000 if done and sb is not None else None,
            {"audio": au, "chat": ch, "llm": llm if done else None,
             "category": cat if done else None, "reason": reason if done else None,
             "title": title if done else None},
            llm_score=llm if done else None))
    chosen = candidates.select(scored, bounds, bounds[1] - bounds[0], threshold, occupied,
                               llm_min=llm_min, speech=speech)
    if not _replace_clips(ctx, chosen, preset, style, name, within):
        ctx.log("Rekaman sudah berhenti: Kandidat blok tidak disimpan, pipeline penuh yang menentukan")
        ctx.progress(100, "Selesai")
        return 0
    with ctx.engine.connect() as conn:
        ids = list(conn.execute(text("SELECT id FROM clips WHERE source_stream_id = :s "
                                     f"AND {REPLACEABLE}"), {"s": sid}).scalars())
    if moved := layouts.follow_cam(ctx.engine, ids):
        ctx.log(f"posisi kamera disesuaikan untuk {len(moved)} Klip")
    ctx.log(f"{len(chosen)} Kandidat Klip (ambang skor {threshold}"
            + (f", Skor LLM min. {llm_min})" if llm_min is not None else ")"))
    ctx.progress(100, "Selesai")
    return len(chosen)


def run(ctx: JobContext, *, judge_factory: Callable[[Engine], HighlightJudge] | None = None) -> int:
    sid = ctx.source_stream_id
    phase = ctx.checkpoint.get("phase")
    if phase == "live_block":
        return _run_live_block(ctx, judge_factory or get_judge)
    with ctx.engine.connect() as conn:
        video, duration, deleted, live = conn.execute(text(
            "SELECT video_path, duration_ms, source_deleted_at, live_analysis_enabled "
            "FROM source_streams WHERE id = :s"), {"s": sid}).one()
        weights, threshold, llm_min = _score_settings(conn)
        bounds = (0, duration or 0) if phase == "preselect" else transcribed_range(conn, sid, duration or 0)
        windows = _load_windows(conn, sid)
    if live and windows and windows[-1].end_ms < (duration or 0):
        # Jendela blok analisis live hanya menutup sebagian stream: hitung ulang dari source.mp4.
        # Cache LLM per start_ms tetap karena store() hanya upsert kolom sinyal.
        windows = []

    if phase == "preselect":
        if windows:
            effective_dur = duration or max((w.end_ms for w in windows), default=0)
            bounds = (0, effective_dur)
            chosen_windows, ranges = select_candidate_ranges(windows, bounds, effective_dur)
            with ctx.engine.begin() as conn:
                preselect.store(conn, sid, windows)
        else:
            if not video or deleted or not Path(video).is_file():
                raise RuntimeError(MSG_NO_SOURCE)
            ctx.progress(10, "Menghitung Sinyal Audio")
            audio = audio_signal.spike_signal(audio_signal.loudness_db_per_second(
                Path(video), should_cancel=ctx.cancel_event.is_set))
            effective_dur = duration or len(audio) * 1000
            bounds = (0, effective_dur)
            ctx.progress(60, "Menghitung Sinyal Chat & memilih kandidat")
            with ctx.engine.begin() as conn:
                chat = chat_signal.stream_chat_signal(conn, sid, effective_dur)
                windows = preselect.build_windows(bounds[0], bounds[1], audio, chat)
                chosen_windows, ranges = select_candidate_ranges(windows, bounds, effective_dur)
                preselect.store(conn, sid, windows)
        total_ms = sum(max(0, e - s) for s, e in ranges)
        ctx.save_checkpoint({
            **ctx.checkpoint,
            "phase": "preselect",
            "candidate_ranges": ranges,
            "candidate_window_count": len(chosen_windows),
        })
        ctx.log(
            f"{len(windows)} jendela, {len(chosen_windows)} kandidat dipilih untuk transkripsi "
            f"({usage.format_duration(total_ms)})"
        )
        ctx.progress(100, "Selesai")
        return len(chosen_windows)

    if windows:
        ctx.log(f"memakai {len(windows)} jendela tersimpan (sinyal & pra-seleksi)")
    else:
        if not video or deleted or not Path(video).is_file():
            raise RuntimeError(MSG_NO_SOURCE)
        ctx.progress(2, "Menghitung Sinyal Audio")
        audio = audio_signal.spike_signal(audio_signal.loudness_db_per_second(
            Path(video), should_cancel=ctx.cancel_event.is_set))
        ctx.progress(15, "Menghitung Sinyal Chat")
        with ctx.engine.begin() as conn:
            chat = chat_signal.stream_chat_signal(conn, sid, duration or 0)
            windows = preselect.build_windows(bounds[0], bounds[1], audio, chat)
            preselect.preselect(windows, bounds[1] - bounds[0], seed=sid)
            preselect.store(conn, sid, windows)
        ctx.log(f"{len(windows)} jendela, {sum(w.preselected for w in windows)} lolos pra-seleksi"
                + ("" if chat is not None else "; Sinyal Chat tidak tersedia"))
    ctx.progress(20, "Menilai jendela dengan LLM")
    _judge(ctx, windows, judge_factory or get_judge)

    return _finish_candidates(ctx, bounds, weights, threshold, llm_min)


@register("score_highlights")
def handle(ctx: JobContext) -> None:
    run(ctx)
