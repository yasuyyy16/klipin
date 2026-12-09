/**
 * Operasi editor timeline (FR-029). Murni, tanpa I/O, hanya impor tipe: diuji dengan
 * `node --test` (`tests/editorOps.test.mjs`).
 *
 * "Waktu sumber" = ms di video stream; "waktu hasil" = ms di video setelah bagian yang
 * dibuang dirapatkan. Posisi lapisan memakai waktu hasil. Aturannya sama dengan server
 * (`klipin/cuts.py`, `klipin/media/composite.py`).
 */
import type { ClipLayer, ClipText } from "../api/assets";

export type Transition = "none" | "fade_black" | "fade_white";

export interface Segment {
  start_ms: number;
  end_ms: number;
  /** kecepatan putar 0,5–2 (nada suara tetap); kosong = 1 */
  speed?: number;
  /** transisi di ujung potongan ke potongan berikutnya; kosong = tanpa */
  transition?: Transition;
}

export const MIN_SPEED = 0.5;
export const MAX_SPEED = 2;
/** Panjang transisi (sama dengan server): separuh di tiap sisi sambungan. */
export const TRANSITION_MS = 500;

const speedOf = (s: Segment) => s.speed ?? 1;
/** Lama potongan di hasil (ms) setelah kecepatan diterapkan (sama dengan `cuts.out_len`). */
export const segLen = (s: Segment) => Math.round((s.end_ms - s.start_ms) / speedOf(s));

export interface EditState {
  segments: Segment[];
  layers: ClipLayer[];
  sourceVolumePct: number;
  /** teks bebas; waktu = waktu hasil */
  texts: ClipText[];
}

export type Selection = { kind: "main" | "layer" | "text"; index: number } | null;
export type Edge = "start" | "end";
export type OpResult = { state: EditState; selection: Selection } | { error: string };

export const MIN_PIECE_MS = 200;
/** BR-004 (sama dengan server): hasil 15 dtk–3 menit, bahan video sumber ≤ 10 menit. */
export const MIN_RESULT_MS = 15_000;
export const MAX_RESULT_MS = 180_000;
export const MAX_SPAN_MS = 600_000;
export const DURATION_RULE = "Durasi klip harus 15 detik–3 menit, dengan bahan video sumber maksimal 10 menit.";
const MAX_SEGMENTS = 50;
const LAYER_LIMIT = 20;
const TEXT_LIMIT = 20;
/** Teks paling pendek & paling panjang (sama dengan server). */
const TEXT_MIN_MS = 100;
const TEXT_MAX_MS = 600_000;
export const BUMPER_MAX_MS = 15_000;
const BUMPER_IMAGE_MS = 3_000;
const BUMPER_MIN_MS = 500;

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
const isTimed = (layer: ClipLayer) => layer.role === "overlay" || layer.role === "audio";
/** durasi file; null untuk gambar (bisa ditampilkan selama apa pun) */
const fileMs = (layer: ClipLayer) => (layer.asset.kind === "image" ? null : layer.asset.duration_ms);

export const totalMs = (segments: Segment[]) =>
  segments.reduce((sum, s) => sum + segLen(s), 0);
/** Awal paling kecil & akhir paling besar di sumber, apa pun urutan potongannya. */
export function bounds(segments: Segment[]): [number, number] {
  return [Math.min(...segments.map((s) => s.start_ms)), Math.max(...segments.map((s) => s.end_ms))];
}
export const spanMs = (segments: Segment[]) => {
  const [lo, hi] = bounds(segments);
  return hi - lo;
};

/** Posisi awal tiap potongan di waktu hasil. */
export function offsets(segments: Segment[]): number[] {
  let done = 0;
  return segments.map((s) => {
    const at = done;
    done += segLen(s);
    return at;
  });
}

/**
 * Waktu sumber → waktu hasil (sama dengan `cuts.to_output`). Potongan boleh disusun ulang; waktu
 * di bagian terbuang menempel ke awal potongan yang menyusul di sumber, atau ke akhir hasil.
 */
export function toOutput(segments: Segment[], sourceMs: number): number {
  let done = 0;
  let after: { start: number; at: number } | null = null;
  for (const s of segments) {
    if (sourceMs >= s.start_ms && sourceMs <= s.end_ms) return done + Math.round((sourceMs - s.start_ms) / speedOf(s));
    if (sourceMs < s.start_ms && (!after || s.start_ms < after.start)) after = { start: s.start_ms, at: done };
    done += segLen(s);
  }
  return after ? after.at : done;
}

/** Rentang sumber [from, to) → rentang di waktu hasil, satu per potongan yang dilewati. */
export function outputSpans(segments: Segment[], fromMs: number, toMs: number): [number, number][] {
  const out: [number, number][] = [];
  let done = 0;
  for (const s of segments) {
    const lo = Math.max(fromMs, s.start_ms);
    const hi = Math.min(toMs, s.end_ms);
    const k = speedOf(s);
    if (hi > lo) out.push([done + Math.round((lo - s.start_ms) / k), done + Math.round((hi - s.start_ms) / k)]);
    done += segLen(s);
  }
  return out;
}

/** Indeks potongan yang memuat `sourceMs` ([awal, akhir)), atau -1 di bagian terbuang. */
export function pieceAt(segments: Segment[], sourceMs: number): number {
  return segments.findIndex((s) => sourceMs >= s.start_ms && sourceMs < s.end_ms);
}

export function toSource(segments: Segment[], outputMs: number): number {
  let done = 0;
  for (const s of segments) {
    const length = segLen(s);
    if (outputMs < done + length) return s.start_ms + Math.round(Math.max(0, outputMs - done) * speedOf(s));
    done += length;
  }
  return segments[segments.length - 1].end_ms;
}

/**
 * Langkah pemutaran berikutnya di pratinjau (waktu sumber), mengikuti urutan potongan.
 * `index` = potongan yang sedang diputar. Hasil `null` = tetap; `{ ms: null }` = selesai.
 */
export function playbackJump(
  segments: Segment[], index: number, sourceMs: number,
): { index: number; ms: number | null } | null {
  const current = segments[index];
  if (current && sourceMs >= current.start_ms - 20 && sourceMs < current.end_ms - 20) return null;
  if (current && sourceMs >= current.end_ms - 20 && sourceMs <= current.end_ms + 400) {
    const next = segments[index + 1];
    return next ? { index: index + 1, ms: next.start_ms } : { index, ms: null };
  }
  // di luar potongan yang diputar (mis. digeser manual): lanjut dari posisi hasil yang sama
  const found = pieceAt(segments, sourceMs);
  if (found >= 0) return found === index ? null : { index: found, ms: sourceMs };
  const at = toOutput(segments, sourceMs);
  if (at >= totalMs(segments)) return { index: segments.length - 1, ms: null };
  const target = toSource(segments, at);
  return { index: pieceAt(segments, target), ms: target };
}

/** Sama dengan `cuts.refit` di server: dipakai saat awal/akhir Klip diubah lewat trimmer. */
export function refit(segments: Segment[], startMs: number, endMs: number): Segment[] {
  const [oldStart, oldEnd] = bounds(segments);
  const kept = segments
    .map((s) => ({
      ...s,
      start_ms: s.start_ms === oldStart && startMs < oldStart ? startMs : Math.max(s.start_ms, startMs),
      end_ms: s.end_ms === oldEnd && endMs > oldEnd ? endMs : Math.min(s.end_ms, endMs),
    }))
    .filter((s) => s.end_ms - s.start_ms >= MIN_PIECE_MS);
  if (kept.length === 0) return [{ start_ms: startMs, end_ms: endMs }];
  return kept;
}

/** Rentang tampil lapisan di waktu hasil. */
export function layerSpan(layer: ClipLayer, clipMs: number): [number, number] {
  let end = layer.duration_ms === null ? clipMs : layer.start_ms + layer.duration_ms;
  const source = fileMs(layer);
  if (source !== null && !layer.loop) {
    end = Math.min(end, layer.start_ms + Math.max(0, source - layer.trim_start_ms));
  }
  return [layer.start_ms, Math.min(end, clipMs)];
}

/**
 * Waktu di dalam file untuk posisi `offsetMs` dari awal balok lapisan (gambar mini & gelombang).
 * File yang diulang (`loop`) kembali ke 0 setelah habis, sama seperti `-stream_loop` di render.
 */
export function fileTimeAt(layer: ClipLayer, offsetMs: number): number {
  const source = fileMs(layer);
  const at = layer.trim_start_ms + Math.max(0, offsetMs);
  if (source === null || source <= 0) return at;
  if (layer.loop && at >= source) return (at - source) % source;
  return Math.min(at, source);
}

export function bumperMs(layer: ClipLayer | undefined): number {
  if (!layer) return 0;
  if (layer.asset.kind === "image") return Math.min(layer.duration_ms ?? BUMPER_IMAGE_MS, BUMPER_MAX_MS);
  const left = Math.max(0, (layer.asset.duration_ms ?? 0) - layer.trim_start_ms);
  return Math.min(layer.duration_ms ?? left, left, BUMPER_MAX_MS);
}

/**
 * Setelah video utama berubah, lapisan tetap menempel pada momen yang sama. Lapisan yang
 * mulai di detik 0 (mis. musik latar) tetap di detik 0.
 */
function relink(layers: ClipLayer[], before: Segment[], after: Segment[]): ClipLayer[] {
  const latest = Math.max(0, totalMs(after) - MIN_PIECE_MS);
  return layers.map((layer) => {
    if (!isTimed(layer) || layer.start_ms === 0) return layer;
    const start = clamp(Math.round(toOutput(after, toSource(before, layer.start_ms))), 0, latest);
    return start === layer.start_ms ? layer : { ...layer, start_ms: start };
  });
}

export function split(state: EditState, selection: Selection, atMs: number): OpResult {
  const at = Math.round(atMs);
  const total = totalMs(state.segments);
  if (selection?.kind === "layer") {
    const layer = state.layers[selection.index];
    if (!layer) return { error: "Pilih balok yang mau dipotong." };
    if (!isTimed(layer)) return { error: "Intro dan outro tidak bisa dipotong. Geser ujungnya saja." };
    const [from, to] = layerSpan(layer, total);
    if (at < from + MIN_PIECE_MS || at > to - MIN_PIECE_MS) {
      return { error: "Geser garis waktu ke tengah balok yang mau dipotong." };
    }
    if (state.layers.length >= LAYER_LIMIT) return { error: `Maksimal ${LAYER_LIMIT} file per klip.` };
    const source = fileMs(layer);
    const trim = layer.trim_start_ms + (at - from);
    const second: ClipLayer = {
      ...layer,
      start_ms: at,
      trim_start_ms: source === null ? layer.trim_start_ms : trim % source,
      duration_ms: layer.duration_ms === null ? null : to - at,
    };
    const layers = [...state.layers];
    layers.splice(selection.index, 1, { ...layer, duration_ms: at - from }, second);
    return { state: { ...state, layers }, selection: { kind: "layer", index: selection.index + 1 } };
  }

  if (selection?.kind === "text") {
    const item = state.texts[selection.index];
    if (!item) return { error: "Pilih teks yang mau dipotong." };
    const [from, to] = textSpan(item, total);
    if (at < from + MIN_PIECE_MS || at > to - MIN_PIECE_MS) {
      return { error: "Geser garis waktu ke tengah teks yang mau dipotong." };
    }
    if (state.texts.length >= TEXT_LIMIT) return { error: `Maksimal ${TEXT_LIMIT} teks per klip.` };
    const texts = [...state.texts];
    texts.splice(selection.index, 1, { ...item, duration_ms: at - from }, { ...item, start_ms: at, duration_ms: to - at });
    return { state: { ...state, texts }, selection: { kind: "text", index: selection.index + 1 } };
  }

  const starts = offsets(state.segments);
  const index = state.segments.findIndex(
    (s, i) => at > starts[i] && at < starts[i] + segLen(s),
  );
  const segment = state.segments[index];
  const cut = segment ? segment.start_ms + Math.round((at - starts[index]) * speedOf(segment)) : 0;
  if (!segment || cut - segment.start_ms < MIN_PIECE_MS || segment.end_ms - cut < MIN_PIECE_MS) {
    return { error: "Garis waktu terlalu dekat dengan ujung potongan." };
  }
  if (state.segments.length >= MAX_SEGMENTS) return { error: "Potongan video sudah terlalu banyak." };
  const segments = [...state.segments];
  // kecepatan ikut ke kedua bagian; transisi tetap di ujung luar (bagian kedua)
  const first: Segment = { ...segment, end_ms: cut };
  delete first.transition;
  segments.splice(index, 1, first, { ...segment, start_ms: cut });
  return { state: { ...state, segments }, selection: { kind: "main", index: index + 1 } };
}

export function remove(state: EditState, selection: Selection): OpResult {
  if (!selection) return { error: "Pilih dulu balok yang mau dihapus." };
  if (selection.kind === "layer") {
    return {
      state: { ...state, layers: state.layers.filter((_, i) => i !== selection.index) },
      selection: null,
    };
  }
  if (selection.kind === "text") {
    return { state: { ...state, texts: state.texts.filter((_, i) => i !== selection.index) }, selection: null };
  }
  if (state.segments.length <= 1) {
    return { error: "Potong dulu videonya, lalu hapus bagian yang tidak dipakai." };
  }
  const segments = state.segments.filter((_, i) => i !== selection.index);
  if (totalMs(segments) < MIN_RESULT_MS && totalMs(segments) < totalMs(state.segments)) {
    return { error: "Tidak bisa dihapus: hasil klip minimal 15 detik." };
  }
  return {
    state: { ...state, segments, layers: relink(state.layers, state.segments, segments) },
    selection: null,
  };
}

/** Gandakan balok terpilih; salinannya diletakkan tepat di belakang aslinya. */
export function duplicate(state: EditState, selection: Selection): OpResult {
  if (!selection) return { error: "Pilih dulu balok yang mau digandakan." };
  const total = totalMs(state.segments);
  if (selection.kind === "layer") {
    const layer = state.layers[selection.index];
    if (!layer) return { error: "Pilih balok yang mau digandakan." };
    if (!isTimed(layer)) return { error: "Intro dan outro tidak bisa digandakan." };
    if (state.layers.length >= LAYER_LIMIT) return { error: `Maksimal ${LAYER_LIMIT} file per klip.` };
    const [from, to] = layerSpan(layer, total);
    if (to > total - MIN_PIECE_MS) return { error: "Tidak ada ruang di belakang balok ini." };
    const copy: ClipLayer = { ...layer, start_ms: to, duration_ms: Math.min(to - from, total - to) };
    const layers = [...state.layers];
    layers.splice(selection.index + 1, 0, copy);
    return { state: { ...state, layers }, selection: { kind: "layer", index: selection.index + 1 } };
  }
  if (selection.kind === "text") {
    const item = state.texts[selection.index];
    if (!item) return { error: "Pilih teks yang mau digandakan." };
    if (state.texts.length >= TEXT_LIMIT) return { error: `Maksimal ${TEXT_LIMIT} teks per klip.` };
    const [from, to] = textSpan(item, total);
    if (to > total - MIN_PIECE_MS) return { error: "Tidak ada ruang di belakang teks ini." };
    const texts = [...state.texts];
    texts.splice(selection.index + 1, 0, { ...item, start_ms: to, duration_ms: Math.min(to - from, total - to) });
    return { state: { ...state, texts }, selection: { kind: "text", index: selection.index + 1 } };
  }
  const segment = state.segments[selection.index];
  if (!segment) return { error: "Pilih potongan video yang mau digandakan." };
  if (state.segments.length >= MAX_SEGMENTS) return { error: "Potongan video sudah terlalu banyak." };
  const segments = [...state.segments];
  segments.splice(selection.index + 1, 0, { ...segment });
  if (totalMs(segments) > MAX_RESULT_MS) return { error: "Tidak bisa digandakan: hasil klip maksimal 3 menit." };
  return {
    state: { ...state, segments, layers: relink(state.layers, state.segments, segments) },
    selection: { kind: "main", index: selection.index + 1 },
  };
}

/**
 * Pindahkan potongan video utama ke urutan lain (seret di jalur Video). `to` = indeks tujuan
 * setelah potongan diangkat. Lapisan tetap di waktu hasilnya, seperti aplikasi editing umumnya.
 */
export function moveSegment(state: EditState, from: number, to: number): OpResult {
  const { segments } = state;
  if (!segments[from]) return { error: "Pilih potongan video yang mau dipindah." };
  const target = clamp(Math.round(to), 0, segments.length - 1);
  if (target === from) return { state, selection: { kind: "main", index: from } };
  const next = [...segments];
  const [moved] = next.splice(from, 1);
  next.splice(target, 0, moved);
  return { state: { ...state, segments: next }, selection: { kind: "main", index: target } };
}

/** Indeks tujuan untuk potongan `from` yang tengahnya sedang berada di waktu hasil `centerMs`. */
export function dropIndex(segments: Segment[], from: number, centerMs: number): number {
  const rest = segments.filter((_, i) => i !== from);
  let done = 0;
  for (let i = 0; i < rest.length; i++) {
    const length = segLen(rest[i]);
    if (centerMs < done + length / 2) return i;
    done += length;
  }
  return rest.length;
}

/**
 * Geser ujung potongan video utama: memendekkan, atau melebarkan lagi dari video sumber.
 * Dijepit agar hasil ≥ 15 detik, bahan ≤ 10 menit, dan hasil ≤ `maxResultMs`. Klip yang belum
 * disetujui boleh melewati 3 menit selagi disusun (`maxResultMs` = `MAX_SPAN_MS`).
 */
export function trimMain(
  state: EditState,
  index: number,
  edge: Edge,
  valueMs: number,
  streamMs: number | null,
  maxResultMs: number = MAX_RESULT_MS,
): EditState {
  const { segments } = state;
  const segment = segments[index];
  const slack = Math.max(0, totalMs(segments) - MIN_RESULT_MS);
  const maxSpan = Math.max(MAX_SPAN_MS, spanMs(segments));
  // batas hasil dihitung di waktu hasil; ujung yang digeser ada di waktu sumber (× kecepatan)
  const k = speedOf(segment);
  const length = segment.end_ms - segment.start_ms;
  const shrink = Math.min(slack * k, Math.max(0, length - MIN_PIECE_MS));
  const grow = Math.max(0, maxResultMs - totalMs(segments)) * k;
  let lo: number;
  let hi: number;
  // tetangga di sumber (bukan di urutan hasil): ujung tidak boleh menimpa potongan lain
  const others = segments.filter((_, i) => i !== index);
  const [otherLo, otherHi] = others.length ? bounds(others) : [segment.start_ms, segment.end_ms];
  if (edge === "start") {
    const before = others.filter((s) => s.end_ms <= segment.start_ms).map((s) => s.end_ms);
    const floor = Math.max(0, ...before, Math.max(otherHi, segment.end_ms) - maxSpan);
    lo = Math.max(floor, segment.start_ms - grow);
    hi = segment.start_ms + shrink;
  } else {
    lo = segment.end_ms - shrink;
    const after = others.filter((s) => s.start_ms >= segment.end_ms).map((s) => s.start_ms);
    const ceiling = Math.min(
      streamMs ?? Number.MAX_SAFE_INTEGER, ...after, Math.min(otherLo, segment.start_ms) + maxSpan,
    );
    hi = Math.min(ceiling, segment.end_ms + grow);
  }
  const value = clamp(Math.round(valueMs), Math.min(lo, hi), Math.max(lo, hi));
  const key = edge === "start" ? "start_ms" : "end_ms";
  if (value === segment[key]) return state;
  const next = segments.map((s, i) => (i === index ? { ...s, [key]: value } : s));
  return { ...state, segments: next, layers: relink(state.layers, segments, next) };
}

const replaceLayer = (state: EditState, index: number, layer: ClipLayer): EditState => ({
  ...state,
  layers: state.layers.map((l, i) => (i === index ? layer : l)),
});

export function moveLayer(state: EditState, index: number, startMs: number): EditState {
  const layer = state.layers[index];
  const latest = Math.max(0, totalMs(state.segments) - MIN_PIECE_MS);
  const start = clamp(Math.round(startMs), 0, latest);
  return start === layer.start_ms ? state : replaceLayer(state, index, { ...layer, start_ms: start });
}

/** Geser ujung balok lapisan sejauh `deltaMs` (melebarkan atau memendekkan). */
export function resizeLayer(state: EditState, index: number, edge: Edge, deltaMs: number): EditState {
  const layer = state.layers[index];
  const delta = Math.round(deltaMs);
  const source = fileMs(layer);

  if (!isTimed(layer)) {
    const length = bumperMs(layer);
    if (edge === "end") {
      const most = Math.min(BUMPER_MAX_MS, source === null ? BUMPER_MAX_MS : source - layer.trim_start_ms);
      return replaceLayer(state, index, {
        ...layer,
        duration_ms: clamp(length + delta, Math.min(BUMPER_MIN_MS, most), most),
      });
    }
    const lowest = source === null ? length - BUMPER_MAX_MS : Math.max(-layer.trim_start_ms, length - BUMPER_MAX_MS);
    const cut = clamp(delta, lowest, Math.max(lowest, length - BUMPER_MIN_MS));
    return replaceLayer(state, index, {
      ...layer,
      trim_start_ms: source === null ? layer.trim_start_ms : layer.trim_start_ms + cut,
      duration_ms: length - cut,
    });
  }

  const total = totalMs(state.segments);
  const [from, to] = layerSpan(layer, total);
  const endless = source === null || layer.loop;
  if (edge === "end") {
    const most = endless ? total : Math.min(total, from + (source - layer.trim_start_ms));
    const end = clamp(to + delta, Math.min(from + MIN_PIECE_MS, most), most);
    // sampai ujung file/klip → "sampai habis", agar ikut bila klip berubah (gambar tetap angka)
    const untilEnd = source !== null && end === most;
    return replaceLayer(state, index, { ...layer, duration_ms: untilEnd ? null : end - from });
  }
  const lowest = endless ? 0 : Math.max(0, from - layer.trim_start_ms);
  const start = clamp(from + delta, lowest, Math.max(lowest, to - MIN_PIECE_MS));
  const moved = start - from;
  let trim = layer.trim_start_ms;
  if (source !== null) trim = (((trim + moved) % source) + source) % source;
  return replaceLayer(state, index, {
    ...layer,
    start_ms: start,
    trim_start_ms: trim,
    duration_ms: layer.duration_ms === null ? null : to - start,
  });
}

export function snap(value: number, targets: number[], threshold: number): number {
  let best = value;
  let distance = threshold;
  for (const target of targets) {
    const gap = Math.abs(target - value);
    if (gap <= distance) {
      best = target;
      distance = gap;
    }
  }
  return best;
}

/**
 * Lajur tiap balok: yang tumpang tindih dengan balok sebelumnya (urutan tumpukan) naik satu
 * lajur, sehingga lajur lebih tinggi = tampil di depan.
 */
export function lanes(spans: [number, number][]): number[] {
  const out: number[] = [];
  spans.forEach(([from, to], i) => {
    let lane = 0;
    for (let j = 0; j < i; j++) {
      if (spans[j][0] < to && spans[j][1] > from) lane = Math.max(lane, out[j] + 1);
    }
    out.push(lane);
  });
  return out;
}

/** Rentang tampil teks di waktu hasil (dipotong di akhir video utama). */
export function textSpan(item: ClipText, clipMs: number): [number, number] {
  return [item.start_ms, Math.min(item.start_ms + item.duration_ms, Math.max(item.start_ms, clipMs))];
}

const replaceText = (state: EditState, index: number, item: ClipText): EditState => ({
  ...state,
  texts: state.texts.map((t, i) => (i === index ? item : t)),
});

export function moveText(state: EditState, index: number, startMs: number): EditState {
  const item = state.texts[index];
  const latest = Math.max(0, totalMs(state.segments) - MIN_PIECE_MS);
  const start = clamp(Math.round(startMs), 0, latest);
  return start === item.start_ms ? state : replaceText(state, index, { ...item, start_ms: start });
}

/** Tarik ujung teks; awal & akhir dijepit ke video utama, durasi minimal 0,1 dtk. */
export function resizeText(state: EditState, index: number, edge: Edge, deltaMs: number): EditState {
  const item = state.texts[index];
  const total = totalMs(state.segments);
  const end = item.start_ms + item.duration_ms;
  if (edge === "start") {
    const start = clamp(Math.round(item.start_ms + deltaMs), 0, end - TEXT_MIN_MS);
    return replaceText(state, index, { ...item, start_ms: start, duration_ms: end - start });
  }
  const nextEnd = clamp(Math.round(end + deltaMs), item.start_ms + TEXT_MIN_MS,
    Math.min(item.start_ms + TEXT_MAX_MS, Math.max(total, item.start_ms + TEXT_MIN_MS)));
  return replaceText(state, index, { ...item, duration_ms: nextEnd - item.start_ms });
}

/** Ubah kecepatan potongan video utama (0,5–2x). Lapisan tetap menempel pada momennya. */
export function setSpeed(state: EditState, index: number, speed: number): OpResult {
  const segment = state.segments[index];
  if (!segment) return { error: "Pilih potongan video yang mau diubah kecepatannya." };
  const value = Math.round(clamp(speed, MIN_SPEED, MAX_SPEED) * 100) / 100;
  const segments = state.segments.map((s, i) => (i === index ? { ...s, speed: value } : s));
  const before = totalMs(state.segments);
  if (totalMs(segments) < MIN_RESULT_MS && totalMs(segments) < before) {
    return { error: "Tidak bisa dipercepat: hasil klip minimal 15 detik." };
  }
  return {
    state: { ...state, segments, layers: relink(state.layers, state.segments, segments) },
    selection: { kind: "main", index },
  };
}

/** Atur transisi di ujung potongan ke potongan berikutnya. */
export function setTransition(state: EditState, index: number, transition: Transition): OpResult {
  if (!state.segments[index]) return { error: "Pilih potongan video dulu." };
  if (index >= state.segments.length - 1 && transition !== "none") {
    return { error: "Potongan terakhir tidak punya sambungan untuk transisi." };
  }
  const segments = state.segments.map((s, i) => (i === index ? { ...s, transition } : s));
  return { state: { ...state, segments }, selection: { kind: "main", index } };
}

/**
 * Kegelapan/keterangan transisi di posisi hasil `outputMs` (0–1) dan warnanya, sama dengan
 * `fade` FFmpeg di render: memudar di separuh akhir potongan, muncul lagi di separuh awal berikutnya.
 */
export function transitionAt(segments: Segment[], outputMs: number): { color: "black" | "white"; amount: number } | null {
  const starts = offsets(segments);
  for (let i = 0; i < segments.length - 1; i++) {
    const kind = segments[i].transition;
    if (!kind || kind === "none") continue;
    const joint = starts[i + 1];
    // tiap sisi memakai separuh transisi, dipendekkan bila potongannya sendiri lebih pendek
    const side = outputMs < joint ? segments[i] : segments[i + 1];
    const half = Math.min(TRANSITION_MS / 2, segLen(side) / 2);
    const distance = Math.abs(outputMs - joint);
    if (distance < half) {
      return { color: kind === "fade_black" ? "black" : "white", amount: 1 - distance / half };
    }
  }
  return null;
}
