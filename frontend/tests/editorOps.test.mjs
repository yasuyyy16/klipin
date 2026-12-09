// Logika editor timeline (FR-029). Jalankan: `pnpm test:unit` (Node ≥ 22.18, tipe TS dilucuti).
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  duplicate, lanes, layerSpan, moveLayer, refit, remove, resizeLayer, snap, split, toOutput, toSource,
  totalMs, trimMain,
} from "../src/editor/ops.ts";

const seg = (start_ms, end_ms) => ({ start_ms, end_ms });
const layer = (over = {}) => ({
  asset_id: 1, role: "overlay", start_ms: 0, duration_ms: null, trim_start_ms: 0, fit: "box",
  x_pct: 50, y_pct: 50, width_pct: 50, volume_pct: 100, loop: false,
  asset: { id: 1, kind: "video", duration_ms: 8000, has_audio: true }, ...over,
});
const image = (over = {}) =>
  layer({ asset: { id: 2, kind: "image", duration_ms: null, has_audio: false }, duration_ms: 3000, ...over });
const state = (segments, layers = []) => ({ segments, layers, sourceVolumePct: 100 });
const ok = (result) => {
  assert.ok(!result.error, result.error);
  return result;
};

test("pemetaan waktu sumber dan hasil bolak-balik", () => {
  const parts = [seg(1000, 11000), seg(40000, 50000)];
  assert.equal(totalMs(parts), 20000);
  assert.equal(toOutput(parts, 45000), 15000);
  assert.equal(toOutput(parts, 25000), 10000);
  assert.equal(toSource(parts, 15000), 45000);
  assert.equal(toSource(parts, 10000), 40000); // sambungan → awal potongan berikutnya
  assert.equal(toSource(parts, 99999), 50000);
});

test("potong lalu hapus bagian tengah video utama", () => {
  let current = state([seg(0, 40000)]);
  current = ok(split(current, null, 10000)).state;
  const second = ok(split(current, null, 15000));
  current = second.state;
  assert.deepEqual(current.segments, [seg(0, 10000), seg(10000, 15000), seg(15000, 40000)]);
  assert.deepEqual(second.selection, { kind: "main", index: 2 });
  current = ok(remove(current, { kind: "main", index: 1 })).state;
  assert.deepEqual(current.segments, [seg(0, 10000), seg(15000, 40000)]);
});

test("potong ditolak di ujung potongan; potongan terakhir dan hasil < 15 dtk tidak bisa dihapus", () => {
  const one = state([seg(0, 20000)]);
  assert.ok(split(one, null, 50).error);
  assert.ok(split(one, null, 20000).error);
  assert.ok(remove(one, { kind: "main", index: 0 }).error);
  assert.ok(remove(one, null).error);
  const two = state([seg(0, 10000), seg(10000, 20000)]);
  assert.match(remove(two, { kind: "main", index: 1 }).error, /15 detik/);
});

test("lapisan ikut momennya saat bagian sebelumnya dihapus; yang mulai di 0 tetap", () => {
  const before = state(
    [seg(0, 5000), seg(5000, 10000), seg(10000, 40000)],
    [image({ start_ms: 20000 }), layer({ role: "audio", start_ms: 0 })],
  );
  const after = ok(remove(before, { kind: "main", index: 1 })).state;
  assert.equal(after.layers[0].start_ms, 15000);
  assert.equal(after.layers[1].start_ms, 0);
});

test("melebarkan ujung video utama dibatasi sumber, tetangga, 3 menit, dan hasil 15 dtk", () => {
  const base = state([seg(10000, 40000)]);
  assert.deepEqual(trimMain(base, 0, "end", 60000, 100000).segments, [seg(10000, 60000)]);
  assert.deepEqual(trimMain(base, 0, "end", 999000, 70000).segments, [seg(10000, 70000)]);
  assert.deepEqual(trimMain(base, 0, "end", 999000, 999000).segments, [seg(10000, 190000)]);
  assert.deepEqual(trimMain(base, 0, "end", 0, 100000).segments, [seg(10000, 25000)]);
  assert.deepEqual(trimMain(base, 0, "start", -500, 100000).segments, [seg(0, 40000)]);
  const cut = state([seg(0, 10000), seg(20000, 40000)]);
  // bagian yang tadi dibuang bisa dikembalikan, tetapi tidak menimpa tetangga
  assert.deepEqual(trimMain(cut, 1, "start", 5000, 100000).segments, [seg(0, 10000), seg(10000, 40000)]);
});

test("batas hasil 3 menit & bahan 10 menit; kandidat boleh melewati 3 menit", () => {
  // hasil sudah 3 menit: tidak bisa dilebarkan, tetapi bisa setelah bagian tengah dibuang
  const full = state([seg(0, 180000)]);
  assert.equal(trimMain(full, 0, "end", 999000, 3600000), full);
  const cut = state([seg(0, 60000), seg(120000, 180000)]);
  assert.deepEqual(trimMain(cut, 1, "end", 999000, 3600000).segments, [seg(0, 60000), seg(120000, 240000)]);
  // bahan (potongan pertama s.d. terakhir) berhenti di 10 menit
  const spread = state([seg(0, 20000), seg(560000, 580000)]);
  assert.equal(trimMain(spread, 1, "end", 999000, 3600000).segments[1].end_ms, 600000);
  // kandidat (batas hasil = batas bahan)
  assert.deepEqual(trimMain(full, 0, "end", 999000, 3600000, 600000).segments, [seg(0, 600000)]);
  // klip yang sudah lebih panjang dari batas tetap bisa dipendekkan, tidak bisa ditambah
  const long = state([seg(0, 400000)]);
  assert.equal(trimMain(long, 0, "end", 999000, 3600000), long);
  assert.equal(trimMain(long, 0, "end", 100000, 3600000).segments[0].end_ms, 100000);
});

test("potong balok lapisan meneruskan titik potong file", () => {
  const result = ok(split(state([seg(0, 30000)], [layer({ start_ms: 2000, trim_start_ms: 1000 })]),
    { kind: "layer", index: 0 }, 5000));
  const [a, b] = result.state.layers;
  assert.deepEqual([a.start_ms, a.duration_ms, a.trim_start_ms], [2000, 3000, 1000]);
  assert.deepEqual([b.start_ms, b.duration_ms, b.trim_start_ms], [5000, null, 4000]);
  assert.deepEqual(layerSpan(b, 30000), [5000, 9000]);
});

test("melebarkan dan memendekkan balok video tidak melewati isi file", () => {
  const base = state([seg(0, 30000)], [layer({ start_ms: 5000, duration_ms: 2000, trim_start_ms: 1000 })]);
  const longer = resizeLayer(base, 0, "end", 60000).layers[0];
  assert.equal(longer.duration_ms, null); // sampai file habis
  assert.deepEqual(layerSpan(longer, 30000), [5000, 12000]);
  const left = resizeLayer(base, 0, "start", -9000).layers[0];
  assert.deepEqual([left.start_ms, left.trim_start_ms, left.duration_ms], [4000, 0, 3000]);
  const shorter = resizeLayer(base, 0, "start", 500).layers[0];
  assert.deepEqual([shorter.start_ms, shorter.trim_start_ms, shorter.duration_ms], [5500, 1500, 1500]);
});

test("gambar bisa dilebarkan sampai ujung klip; intro dibatasi 15 dtk", () => {
  const base = state([seg(0, 30000)], [image({ start_ms: 1000 }), image({ role: "intro" })]);
  assert.equal(resizeLayer(base, 0, "end", 99999).layers[0].duration_ms, 29000);
  assert.equal(resizeLayer(base, 1, "end", 99999).layers[1].duration_ms, 15000);
  assert.ok(split(base, { kind: "layer", index: 1 }, 1000).error);
});

test("geser lapisan dijepit di dalam klip; snap, lajur, dan refit", () => {
  const base = state([seg(0, 20000)], [image()]);
  assert.equal(moveLayer(base, 0, -50).layers[0].start_ms, 0);
  assert.equal(moveLayer(base, 0, 50000).layers[0].start_ms, 19800);
  assert.equal(snap(1010, [0, 1000, 5000], 40), 1000);
  assert.equal(snap(1100, [1000], 40), 1100);
  assert.deepEqual(lanes([[0, 10], [5, 15], [12, 20], [30, 40]]), [0, 1, 2, 0]);
  assert.deepEqual(refit([seg(0, 10000), seg(40000, 50000)], 20000, 48000), [seg(40000, 48000)]);
});

test("fileTimeAt: posisi di balok -> waktu di file, ikut potongan awal & pengulangan", async () => {
  const { fileTimeAt } = await import("../src/editor/ops.ts");
  const video = layer({ trim_start_ms: 2000 });
  assert.equal(fileTimeAt(video, 0), 2000);
  assert.equal(fileTimeAt(video, 3000), 5000);
  assert.equal(fileTimeAt(video, 99_000), 8000); // berhenti di ujung file
  const looped = layer({ trim_start_ms: 2000, loop: true });
  assert.equal(fileTimeAt(looped, 6000), 0); // 8000 = ujung, kembali ke awal
  assert.equal(fileTimeAt(looped, 7500), 1500);
  assert.equal(fileTimeAt(looped, 6000 + 8000 + 500), 500);
  const image = layer({ asset: { id: 2, kind: "image", duration_ms: null, has_audio: false } });
  assert.equal(fileTimeAt(image, 4000), 4000);
});

test("susun ulang potongan: pemetaan waktu, seret, pemutaran, trimmer", async () => {
  const ops = await import("../src/editor/ops.ts");
  const parts = [seg(40_000, 50_000), seg(0, 10_000)]; // sama dengan REORDERED di tes backend
  assert.deepEqual(ops.bounds(parts), [0, 50_000]);
  assert.equal(ops.spanMs(parts), 50_000);
  assert.deepEqual([45_000, 0, 5_000, 25_000, 55_000].map((s) => ops.toOutput(parts, s)),
    [5_000, 10_000, 15_000, 0, 20_000]);
  assert.equal(ops.toSource(parts, 12_000), 2_000);
  assert.deepEqual(ops.outputSpans(parts, 9_000, 41_000), [[0, 1_000], [19_000, 20_000]]);

  // seret: potongan kedua dibawa ke depan
  const three = { segments: [seg(0, 5_000), seg(10_000, 15_000), seg(20_000, 25_000)], layers: [], sourceVolumePct: 100 };
  assert.equal(ops.dropIndex(three.segments, 2, 1_000), 0);
  assert.equal(ops.dropIndex(three.segments, 0, 9_000), 2);
  const moved = ops.moveSegment(three, 2, 0);
  assert.deepEqual(moved.state.segments.map((s) => s.start_ms), [20_000, 0, 10_000]);
  assert.deepEqual(moved.selection, { kind: "main", index: 0 });

  // pemutaran: ujung potongan pertama (50 dtk) lompat ke awal potongan kedua (0 dtk)
  assert.equal(ops.playbackJump(parts, 0, 45_000), null);
  assert.deepEqual(ops.playbackJump(parts, 0, 49_990), { index: 1, ms: 0 });
  assert.deepEqual(ops.playbackJump(parts, 1, 9_995), { index: 1, ms: null }); // selesai
  assert.deepEqual(ops.playbackJump(parts, 0, 25_000), { index: 0, ms: 40_000 }); // bagian terbuang

  // trimmer melebarkan potongan yang memuat ujung sumber
  assert.deepEqual(ops.refit(parts, 0, 55_000), [seg(40_000, 55_000), seg(0, 10_000)]);
  // ujung tidak boleh menimpa potongan lain di sumber, walau letaknya di urutan lain
  const state = { segments: parts, layers: [], sourceVolumePct: 100 };
  const grown = ops.trimMain(state, 1, "end", 45_000, 60_000, 600_000);
  assert.equal(grown.segments[1].end_ms, 40_000);
});

test("kecepatan & transisi: panjang hasil, pemetaan waktu, potong, fade pratinjau", async () => {
  const ops = await import("../src/editor/ops.ts");
  // sama dengan test_speed_and_transition_mapping di server
  const parts = [{ start_ms: 0, end_ms: 10_000, speed: 2, transition: "fade_black" }, seg(40_000, 50_000)];
  assert.equal(ops.totalMs(parts), 15_000);
  assert.deepEqual([4_000, 10_000, 45_000].map((s) => ops.toOutput(parts, s)), [2_000, 5_000, 10_000]);
  assert.equal(ops.toSource(parts, 2_500), 5_000);
  assert.deepEqual(ops.outputSpans(parts, 8_000, 42_000), [[4_000, 5_000], [5_000, 7_000]]);

  // potong di 2 dtk hasil = 4 dtk sumber; kecepatan ikut, transisi tetap di ujung luar
  const state = { segments: parts, layers: [], sourceVolumePct: 100, texts: [] };
  const cut = ops.split(state, { kind: "main", index: 0 }, 2_000);
  assert.deepEqual(cut.state.segments.slice(0, 2), [
    { start_ms: 0, end_ms: 4_000, speed: 2 },
    { start_ms: 4_000, end_ms: 10_000, speed: 2, transition: "fade_black" },
  ]);

  // fade hitam sama dengan render: 250 ms tiap sisi sambungan di 5 dtk hasil
  assert.equal(ops.transitionAt(parts, 4_000), null);
  assert.deepEqual(ops.transitionAt(parts, 5_000), { color: "black", amount: 1 });
  assert.equal(ops.transitionAt(parts, 4_875).amount, 0.5);
  assert.equal(ops.transitionAt(parts, 5_250), null);

  // kecepatan dijepit 0,5–2; mempercepat sampai < 15 dtk ditolak
  const slow = ops.setSpeed(state, 1, 0.1);
  assert.equal(slow.state.segments[1].speed, 0.5);
  assert.ok("error" in ops.setSpeed({ ...state, segments: [seg(0, 16_000)] }, 0, 2));
  assert.ok("error" in ops.setTransition(state, 1, "fade_white")); // potongan terakhir
});

test("gandakan potongan, lapisan, dan teks diletakkan di belakang aslinya", () => {
  const main = ok(duplicate(state([seg(0, 20000)]), { kind: "main", index: 0 }));
  assert.deepEqual(main.state.segments, [seg(0, 20000), seg(0, 20000)]);
  assert.deepEqual(main.selection, { kind: "main", index: 1 });

  const withLayer = state([seg(0, 30000)], [image({ start_ms: 2000, duration_ms: 3000 })]);
  const lay = ok(duplicate(withLayer, { kind: "layer", index: 0 }));
  assert.equal(lay.state.layers[1].start_ms, 5000);
  assert.equal(lay.state.layers[1].duration_ms, 3000);

  const withText = { ...state([seg(0, 30000)]), texts: [{ text: "A", start_ms: 0, duration_ms: 4000 }] };
  const txt = ok(duplicate(withText, { kind: "text", index: 0 }));
  assert.equal(txt.state.texts[1].start_ms, 4000);

  assert.ok(duplicate(state([seg(0, 100000)]), { kind: "main", index: 0 }).error, "melewati 3 menit ditolak");
  assert.ok(duplicate(state([seg(0, 20000)]), null).error);
});
