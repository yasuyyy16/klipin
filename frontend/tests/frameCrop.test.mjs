// Kotak Area tampil 16:9 (F-21). Jalankan: `pnpm test:unit`.
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  dragFrameCropCorner, fitFrameCrop, moveFrameCrop, resizeFrameCrop,
} from "../src/editor/frameCrop.ts";

const ratioOf = (c, aspect) => (c.w * aspect) / c.h;
const near = (a, b) => assert.ok(Math.abs(a - b) < 1e-4, `${a} ≈ ${b}`);

test("seluruh frame: sumber 16:9 penuh, sumber 4:3 jadi pita tengah", () => {
  assert.deepEqual(fitFrameCrop(null, 16 / 9), { x: 0, y: 0, w: 1, h: 1 });
  assert.deepEqual(fitFrameCrop(null, 4 / 3), { x: 0, y: 0.125, w: 1, h: 0.75 });
});

test("kotak bukan 16:9 dipaskan ke 16:9 dengan pusat sama", () => {
  const c = fitFrameCrop({ x: 0.2, y: 0.2, w: 0.4, h: 0.6 }, 16 / 9);
  near(ratioOf(c, 16 / 9), 16 / 9);
  near(c.x + c.w / 2, 0.4);
  near(c.y + c.h / 2, 0.5);
});

test("geser dibatasi di dalam frame", () => {
  assert.deepEqual(moveFrameCrop({ x: 0.45, y: 0.1, w: 0.5, h: 0.5 }, 0.2, -0.3),
    { x: 0.5, y: 0, w: 0.5, h: 0.5 });
});

test("ubah ukuran menjaga pusat, rasio, dan batas minimum 5%", () => {
  const c = resizeFrameCrop({ x: 0, y: 0, w: 1, h: 1 }, 0.5, 16 / 9);
  assert.deepEqual(c, { x: 0.25, y: 0.25, w: 0.5, h: 0.5 });
  const tiny = resizeFrameCrop(c, 0.01, 4 / 3);
  assert.ok(tiny.w >= 0.05 && tiny.h >= 0.05);
  near(ratioOf(tiny, 4 / 3), 16 / 9);
});

test("tarik sudut kanan-bawah: sudut kiri-atas tetap, tidak keluar frame", () => {
  const c = dragFrameCropCorner({ x: 0.1, y: 0.1, w: 0.4, h: 0.4 }, "se", 0.9, 16 / 9);
  assert.equal(c.x, 0.1);
  assert.equal(c.y, 0.1);
  assert.ok(c.x + c.w <= 1 + 1e-9 && c.y + c.h <= 1 + 1e-9);
  near(ratioOf(c, 16 / 9), 16 / 9);
  const nw = dragFrameCropCorner({ x: 0.5, y: 0.5, w: 0.4, h: 0.4 }, "nw", 0.1, 16 / 9);
  near(nw.x + nw.w, 0.9);
  near(nw.y + nw.h, 0.9);
});
