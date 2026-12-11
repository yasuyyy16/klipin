// Pratinjau subtitle meniru libass. Jalankan: `pnpm test:unit` (Node ≥ 22.18, tipe TS dilucuti).
import assert from "node:assert/strict";
import { test } from "node:test";

import {
  WRAP_WIDTH_PCT, outlineShadow, previewFontPx, winHeightEm, wrapWidthPct,
} from "../src/editor/subtitleLook.ts";

test("Montserrat memakai tinggi win dari berkas font, font lain memakai ukuran terukur", () => {
  assert.equal(winHeightEm("Montserrat"), 1.562);
  assert.equal(winHeightEm(" montserrat ", 1.22), 1.562);
  assert.equal(winHeightEm("Arial", 1.117), 1.117);
  assert.equal(winHeightEm("Arial", null), 1);
  assert.equal(winHeightEm("Arial", 9), 1);
});

test("font_size ASS setara em libass: 64 di kanvas 1920 = 40,97 px untuk Montserrat", () => {
  assert.ok(Math.abs(previewFontPx(64, 1920, 1.562) - 40.97) < 0.01);
  // pratinjau setinggi 560 px diskalakan sebanding, tanpa pembulatan
  assert.ok(Math.abs(previewFontPx(64, 560, 1.562) - (40.97 * 560) / 1920) < 0.01);
});

test("lebar bungkus = 1080 - 2 x 86 px, sama dengan MARGIN_X di ass.py", () => {
  assert.ok(Math.abs(WRAP_WIDTH_PCT - (908 / 1080) * 100) < 1e-9);
});

test("outline diskalakan ke tinggi pratinjau dan tanpa bayangan jatuh", () => {
  assert.equal(outlineShadow("#000000", 0, 560), undefined);
  const ring = outlineShadow("#000000", 4, 1920).split(", ");
  assert.equal(ring.length, 16);
  assert.equal(ring[0], "4.00px 0.00px 0 #000000");
  assert.ok(ring.every((s) => s.endsWith(" 0 #000000")));
  assert.equal(outlineShadow("#000000", 4, 960).split(", ")[0], "2.00px 0.00px 0 #000000");
});

test("kanvas 16:9: font tidak diskalakan, jadi 1 px ASS = tinggi pratinjau / 1080", () => {
  assert.equal(previewFontPx(108, 540, 1, 1080), 54);
  assert.equal(previewFontPx(192, 960, 1), 96);
  assert.equal(outlineShadow("#000", 10, 540, 1080)?.split(", ")[0], "5.00px 0.00px 0 #000");
});

test("lebar bungkus mengikuti lebar kanvas dikurangi margin 2 x 86 px", () => {
  assert.equal(wrapWidthPct(), WRAP_WIDTH_PCT);
  assert.ok(Math.abs(wrapWidthPct(1920) - ((1920 - 172) / 1920) * 100) < 1e-9);
});
