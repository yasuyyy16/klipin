"""Alat evaluasi T-061 (A/B penyedia transkripsi) & T-062 (metrik kualitas), 09-testing.md §4.2.

Semua berkas ditulis ke `{KLIPIN_HOME}/eval/stream_{id}_{start_ms}/`:
`audio.flac` (potongan 10 menit), `{penyedia}.json` (hasil + waktu proses), `reference.txt`
(transkrip acuan yang dikoreksi Pengguna), dan `score.json` (hasil perbandingan).
"""

from __future__ import annotations

import itertools
import json
import re
import subprocess
import time
from collections import Counter
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, text

from klipin import layouts
from klipin.config import get_config
from klipin.media.probe import ffmpeg_bin
from klipin.providers.transcriber import AudioChunk, FakeTranscriber, Transcriber

PROVIDERS = ("deepgram", "assemblyai")
SLICE_MS = 600_000  # 10 menit, sama dengan CHUNK_MS handler transcribe
TOP_N = 10
APPROVED = ("approved", "rendering", "rendered", "render_failed")
WORD_RE = re.compile(r"[\w']+", re.UNICODE)
SPEAKER_RE = re.compile(r"^\[([^\]]+)\]\s*(.*)$")
LANG_RE = re.compile(r"^#\s*bahasa\s*:\s*(\S+)", re.IGNORECASE)


class EvalError(Exception):
    """Gagal yang ditampilkan ke Pengguna (Bahasa Indonesia)."""


@dataclass(frozen=True)
class RefWord:
    word: str
    speaker: str | None


# ---------- berkas & potongan audio ----------

def eval_dir(home: Path, stream_id: int, start_ms: int) -> Path:
    return home / "eval" / f"stream_{int(stream_id)}_{int(start_ms)}"


def _stream_video(engine: Engine, stream_id: int) -> Path:
    with engine.connect() as conn:
        row = conn.execute(text(
            "SELECT video_path, source_deleted_at FROM source_streams WHERE id = :s"),
            {"s": stream_id}).first()
    if row is None:
        raise EvalError(f"Stream Sumber #{stream_id} tidak ditemukan.")
    if not row[0] or row[1] or not Path(row[0]).is_file():
        raise EvalError(f"Video sumber Stream #{stream_id} tidak tersedia.")
    return Path(row[0])


def cut_audio(video: Path, start_ms: int, out: Path, length_ms: int = SLICE_MS) -> Path:
    """Potong audio mono 16 kHz FLAC, format yang sama dengan handler `transcribe`."""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_suffix(".tmp.flac")
    res = subprocess.run(
        [ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y", "-ss",
         f"{start_ms / 1000:.3f}", "-t", f"{length_ms / 1000:.3f}", "-i", str(video),
         "-vn", "-ac", "1", "-ar", "16000", "-c:a", "flac", str(tmp)],
        capture_output=True, text=True, check=False)
    if res.returncode != 0 or not tmp.is_file():
        tmp.unlink(missing_ok=True)
        raise EvalError("Gagal memotong audio dari video sumber.")
    tmp.replace(out)
    return out


def make_transcriber(provider: str, api_key: str) -> Transcriber:
    if get_config().klipin_providers == "fake":
        return FakeTranscriber(api_key=api_key)
    if provider == "deepgram":
        from klipin.providers.transcriber.deepgram import DeepgramTranscriber

        return DeepgramTranscriber(api_key)
    if provider == "assemblyai":
        from klipin.providers.transcriber.assemblyai import AssemblyAITranscriber

        return AssemblyAITranscriber(api_key)
    raise EvalError(f"Penyedia {provider} tidak dikenal (pilih: {', '.join(PROVIDERS)}).")


def run_provider(engine: Engine, home: Path, stream_id: int, start_ms: int, provider: str,
                 api_key: str) -> Path:
    """Transkripsi satu potongan 10 menit oleh `provider`; hasil + waktu proses ke JSON."""
    folder = eval_dir(home, stream_id, start_ms)
    audio = folder / "audio.flac"
    if not audio.is_file():
        cut_audio(_stream_video(engine, stream_id), start_ms, audio)
    transcriber = make_transcriber(provider, api_key)
    chunk = AudioChunk(path=audio, index=0, start_ms=start_ms, end_ms=start_ms + SLICE_MS)
    began = time.monotonic()
    result = transcriber.transcribe(chunk)
    elapsed = time.monotonic() - began
    words = [{"start_ms": w.start_ms, "end_ms": w.end_ms, "word": w.word,
              "speaker": w.speaker if w.speaker is not None else u.speaker}
             for u in result.utterances for w in u.words]
    out = folder / f"{provider}.json"
    out.write_text(json.dumps({
        "provider": provider, "stream_id": stream_id, "start_ms": start_ms,
        "end_ms": start_ms + SLICE_MS, "language": result.language,
        "elapsed_s": round(elapsed, 2), "words": words,
    }, ensure_ascii=False, indent=1), encoding="utf-8")
    return out


# ---------- transkrip acuan ----------

def reference_draft(result: dict[str, Any]) -> str:
    """Draf `reference.txt` dari hasil satu penyedia: satu baris per giliran bicara."""
    labels: dict[Any, str] = {}
    lines: list[str] = []
    current: Any = object()
    for w in result.get("words", []):
        spk = w.get("speaker")
        if spk not in labels:
            labels[spk] = chr(ord("A") + len(labels)) if len(labels) < 26 else str(spk)
        if spk != current or not lines:
            lines.append(f"[{labels[spk]}]")
            current = spk
        lines[-1] += " " + str(w["word"])
    lang = result.get("language") or "id"
    header = [
        f"# bahasa: {lang}",
        "# Transkrip acuan: koreksi kata dan label pembicara sampai sesuai audio.",
        "# Satu baris per giliran bicara, diawali label pembicara, mis. [A] atau [B].",
        "# Ganti baris 'bahasa' bila bahasa audio sebenarnya berbeda.",
    ]
    return "\n".join(header + lines) + "\n"


def parse_reference(raw: str) -> tuple[str | None, list[RefWord]]:
    language: str | None = None
    words: list[RefWord] = []
    for line in raw.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("#"):
            if m := LANG_RE.match(s):
                language = m.group(1)
            continue
        speaker = None
        if m := SPEAKER_RE.match(s):
            speaker, s = m.group(1).strip(), m.group(2)
        words.extend(RefWord(t, speaker) for t in normalize(s))
    return language, words


def normalize(text_: str) -> list[str]:
    """Huruf kecil, tanda baca dibuang (kata, angka, dan apostrof dipertahankan)."""
    return [t for t in WORD_RE.findall(text_.lower().replace("_", " ")) if t.strip("'")]


# ---------- perbandingan ----------

def align(ref: list[str], hyp: list[str]) -> tuple[dict[str, int], list[tuple[int, int]]]:
    """Levenshtein per kata; hitungan S/D/I + pasangan (ref_i, hyp_j) yang sejajar."""
    n, m = len(ref), len(hyp)
    prev = list(range(m + 1))
    back = [bytearray(m + 1) for _ in range(n + 1)]  # 0 cocok/ganti, 1 hapus, 2 sisip
    for j in range(1, m + 1):
        back[0][j] = 2
    for i in range(1, n + 1):
        cur = [i] + [0] * m
        back[i][0] = 1
        r = ref[i - 1]
        row = back[i]
        for j in range(1, m + 1):
            diag = prev[j - 1] + (r != hyp[j - 1])
            dele = prev[j] + 1
            ins = cur[j - 1] + 1
            if diag <= dele and diag <= ins:
                cur[j] = diag
            elif dele <= ins:
                cur[j], row[j] = dele, 1
            else:
                cur[j], row[j] = ins, 2
        prev = cur
    counts = {"substitutions": 0, "deletions": 0, "insertions": 0}
    pairs: list[tuple[int, int]] = []
    i, j = n, m
    while i > 0 or j > 0:
        op = back[i][j]
        if i > 0 and j > 0 and op == 0:
            if ref[i - 1] != hyp[j - 1]:
                counts["substitutions"] += 1
            pairs.append((i - 1, j - 1))
            i, j = i - 1, j - 1
        elif i > 0 and (op == 1 or j == 0):
            counts["deletions"] += 1
            i -= 1
        else:
            counts["insertions"] += 1
            j -= 1
    pairs.reverse()
    return counts, pairs


def speaker_accuracy(ref_spk: list[str | None], hyp_spk: list[Any],
                     pairs: list[tuple[int, int]]) -> float | None:
    """Persentase kata sejajar yang label pembicaranya benar, setelah pemetaan label terbaik."""
    joined = [(ref_spk[i], hyp_spk[j]) for i, j in pairs
              if ref_spk[i] is not None and hyp_spk[j] is not None]
    refs = sorted({r for r, _ in joined})
    if len(refs) < 2 or not joined:
        return None
    counts = Counter(joined)
    hyps = sorted({str(h) for _, h in joined})
    best = 0
    if len(hyps) <= 6 and len(refs) <= 6:
        for perm in itertools.permutations(refs + [None] * max(0, len(hyps) - len(refs)),
                                           len(hyps)):
            mapping = dict(zip(hyps, perm, strict=True))
            best = max(best, sum(c for (r, h), c in counts.items() if mapping[str(h)] == r))
    else:  # terlalu banyak label: tiap label penyedia ke label acuan tersering
        for h in hyps:
            best += max(c for (_, hh), c in counts.items() if str(hh) == h)
    return round(best / len(joined) * 100, 1)


def _lang_ok(expected: str | None, detected: str | None) -> bool | None:
    if not expected or not detected:
        return None
    return expected.lower().split("-")[0] == detected.lower().split("-")[0]


def score(home: Path, stream_id: int, start_ms: int) -> dict[str, Any]:
    folder = eval_dir(home, stream_id, start_ms)
    ref_file = folder / "reference.txt"
    if not ref_file.is_file():
        raise EvalError(f"Transkrip acuan belum ada: {ref_file}")
    language, ref = parse_reference(ref_file.read_text(encoding="utf-8"))
    if not ref:
        raise EvalError("Transkrip acuan kosong.")
    ref_words = [w.word for w in ref]
    results: dict[str, Any] = {}
    for provider in PROVIDERS:
        f = folder / f"{provider}.json"
        if not f.is_file():
            continue
        data = json.loads(f.read_text(encoding="utf-8"))
        hyp_words: list[str] = []
        hyp_spk: list[Any] = []
        for w in data["words"]:
            for t in normalize(str(w["word"])):
                hyp_words.append(t)
                hyp_spk.append(w.get("speaker"))
        counts, pairs = align(ref_words, hyp_words)
        edits = sum(counts.values())
        results[provider] = {
            **counts,
            "ref_words": len(ref_words),
            "hyp_words": len(hyp_words),
            "edit_pct": round(edits / len(ref_words) * 100, 1),
            "speaker_accuracy_pct": speaker_accuracy([w.speaker for w in ref], hyp_spk, pairs),
            "language_detected": data.get("language"),
            "language_ok": _lang_ok(language, data.get("language")),
            "elapsed_s": data.get("elapsed_s"),
        }
    if not results:
        raise EvalError("Belum ada hasil penyedia. Jalankan `klipin eval transcribe` dulu.")
    out = {"stream_id": stream_id, "start_ms": start_ms, "language": language,
           "providers": results}
    (folder / "score.json").write_text(json.dumps(out, ensure_ascii=False, indent=1),
                                       encoding="utf-8")
    return out


# ---------- metrik T-062 dari database ----------

def _subtitle_counts(conn, clip: Any) -> tuple[int, int]:
    """(kata total, kata diedit) di rentang Klip; edit = penggantian teks atau disembunyikan."""
    rows = conn.execute(text(
        "SELECT id, word FROM transcript_words WHERE source_stream_id = :s "
        "AND end_ms > :a AND start_ms < :b"),
        {"s": clip["source_stream_id"], "a": clip["start_ms"], "b": clip["end_ms"]}).all()
    raw = clip["subtitle_overrides"]
    overrides = (json.loads(raw) if isinstance(raw, str) else raw) or {}
    edited_map = overrides.get("words") or {}
    edited = sum(1 for wid, word in rows
                 if str(wid) in edited_map and edited_map[str(wid)] != word)
    return len(rows), edited


def stream_metrics(engine: Engine, stream_id: int) -> dict[str, Any]:
    with engine.connect() as conn:
        stream = conn.execute(text(
            "SELECT id, title, detected_language FROM source_streams WHERE id = :s"),
            {"s": stream_id}).mappings().first()
        if stream is None:
            raise EvalError(f"Stream Sumber #{stream_id} tidak ditemukan.")
        clips = conn.execute(text(
            "SELECT c.*, p.code AS preset_code FROM clips c "
            "JOIN layout_presets p ON p.id = c.layout_preset_id "
            "WHERE c.source_stream_id = :s ORDER BY c.score DESC, c.id"),
            {"s": stream_id}).mappings().all()

        top = [c for c in clips if c["origin"] == "auto"][:TOP_N]
        good = sum(c["status"] in APPROVED for c in top)
        bad = sum(c["status"] == "rejected" for c in top)

        layout_clips = [c for c in clips
                        if c["status"] in APPROVED and c["preset_code"] in ("gaming", "irl")]
        corrected = sum(layouts.effective_regions(conn, int(c["id"]))[0] == "clip"
                        for c in layout_clips)

        sub_total = sub_edited = 0
        sub_clips = [c for c in clips
                     if c["status"] in APPROVED and c["subtitle_language"] == "source"][:TOP_N]
        for c in sub_clips:
            total, edited = _subtitle_counts(conn, c)
            sub_total += total
            sub_edited += edited

    def pct(a: int, b: int) -> float | None:
        return round(a / b * 100, 1) if b else None

    return {
        "stream_id": stream_id, "title": stream["title"], "language": stream["detected_language"],
        "candidates": {"top": len(top), "approved": good, "rejected": bad,
                       "undecided": len(top) - good - bad, "relevant_pct": pct(good, good + bad)},
        "layout": {"clips": len(layout_clips), "corrected": corrected,
                   "ok_pct": pct(len(layout_clips) - corrected, len(layout_clips))},
        "subtitle": {"clips": len(sub_clips), "words": sub_total, "edited": sub_edited,
                     "unedited_pct": pct(sub_total - sub_edited, sub_total)},
    }


def _fmt(v: Any, suffix: str = "%") -> str:
    return "—" if v is None else f"{v}{suffix}"


def build_report(engine: Engine, home: Path, stream_ids: list[int]) -> str:
    metrics = [stream_metrics(engine, s) for s in stream_ids]
    now = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    out = [f"# Laporan evaluasi kualitas Klipin ({now})", "",
           ("Metrik otomatis dihitung dari database (09-testing.md §4.2, keputusan #81). "
            "Baris bertanda _(manual)_ diisi Pengguna."), "",
           "## T-062 per stream", "",
           ("| Stream | Bahasa | Kandidat relevan (≥ 50%) | Layout tepat (≥ 80%) | "
            "Subtitle tidak diedit (≥ 90%) |"),
           "|---|---|---|---|---|"]
    for m in metrics:
        c, lay, sub = m["candidates"], m["layout"], m["subtitle"]
        out.append(
            f"| #{m['stream_id']} {m['title'] or ''} | {m['language'] or '—'} | "
            f"{_fmt(c['relevant_pct'])} ({c['approved']} setuju, {c['rejected']} tolak, "
            f"{c['undecided']} belum dari {c['top']}) | "
            f"{_fmt(lay['ok_pct'])} ({lay['corrected']} dikoreksi dari {lay['clips']}) | "
            f"{_fmt(sub['unedited_pct'])} ({sub['edited']} dari {sub['words']} kata, "
            f"{sub['clips']} klip) |")
    out += ["", ("Catatan: Layout tepat menghitung Klip Gaming/IRL yang disetujui tanpa Region "
                 "Cam per Klip; default Kanal yang disimpan tidak dihitung sebagai koreksi. "
                 "Subtitle dihitung pada Klip berbahasa asli."), "",
            "## T-062 metrik manual", "",
            "| Metrik | Target | Hasil _(manual)_ |", "|---|---|---|",
            ("| Kerja manual: Kandidat → `rendered` + Paket Unggah tersalin | ≤ 3 menit/klip; "
             "≤ 30 detik/platform | |"),
            "| Penanda live: klik \"Klip 60 detik terakhir\" → bisa direview | ≤ 2 menit | |",
            "| Keterbacaan di HP (10 Klip `360×640` dari `qa-sheet`) | 100% | |", "",
            "## T-061 A/B transkripsi", ""]
    rows = []
    for s in stream_ids:
        for f in sorted((home / "eval").glob(f"stream_{int(s)}_*/score.json")):
            data = json.loads(f.read_text(encoding="utf-8"))
            for provider, r in data["providers"].items():
                rows.append(
                    f"| #{data['stream_id']} @ {data['start_ms'] // 1000} dtk | {provider} | "
                    f"{_fmt(r['edit_pct'])} | {_fmt(r['speaker_accuracy_pct'])} | "
                    f"{'—' if r['language_ok'] is None else ('ya' if r['language_ok'] else 'tidak')}"
                    f" ({r['language_detected'] or '—'}) | {_fmt(r['elapsed_s'], ' dtk')} |")
    if rows:
        out += [("| Potongan | Penyedia | Kata perlu diedit | Label pembicara benar | "
                 "Bahasa benar | Waktu proses |"), "|---|---|---|---|---|---|", *rows]
    else:
        out.append("Belum ada `score.json`. Jalankan `klipin eval score` per potongan.")
    return "\n".join(out) + "\n"
