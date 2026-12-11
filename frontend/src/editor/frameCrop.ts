// Kotak Area tampil Klip 16:9 (F-21), pecahan 0..1 frame sumber. Rasio dikunci 16:9 dalam piksel
// sumber; `srcAspect` = lebar / tinggi sumber. `fitFrameCrop` sama dengan `layout/frame_crop.fit`.
import type { FrameCrop } from "../api/clips";

export const MIN_SIZE = 0.05;
const RATIO = 16 / 9;

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));
const r6 = (v: number) => Math.round(v * 1e6) / 1e6;
const heightFor = (w: number, srcAspect: number) => (w * srcAspect) / RATIO;
/** lebar terkecil & terbesar yang membuat kotak 16:9 muat dan ≥ 5% di kedua sisi */
const widthRange = (srcAspect: number): [number, number] => [
  Math.max(MIN_SIZE, (MIN_SIZE * RATIO) / srcAspect),
  Math.min(1, RATIO / srcAspect),
];

/** Kotak 16:9 tepat di dalam `crop` (atau seluruh frame), titik tengah sama bila muat. */
export function fitFrameCrop(crop: FrameCrop | null, srcAspect: number): FrameCrop {
  const W = srcAspect;
  let cx = W / 2, cy = 0.5, cw = W, ch = 1;
  if (crop) {
    cw = crop.w * W;
    ch = crop.h;
    cx = crop.x * W + cw / 2;
    cy = crop.y + ch / 2;
  }
  if (cw / ch > RATIO) cw = ch * RATIO;
  else ch = cw / RATIO;
  const s = Math.min(1, W / cw, 1 / ch);
  cw *= s;
  ch *= s;
  const x0 = clamp(cx - cw / 2, 0, W - cw);
  const y0 = clamp(cy - ch / 2, 0, 1 - ch);
  return { x: r6(x0 / W), y: r6(y0), w: r6(cw / W), h: r6(ch) };
}

export function moveFrameCrop(c: FrameCrop, dx: number, dy: number): FrameCrop {
  return { ...c, x: r6(clamp(c.x + dx, 0, 1 - c.w)), y: r6(clamp(c.y + dy, 0, 1 - c.h)) };
}

/** Ubah lebar ke `w` dengan pusat tetap. */
export function resizeFrameCrop(c: FrameCrop, w: number, srcAspect: number): FrameCrop {
  const [minW, maxW] = widthRange(srcAspect);
  const nw = clamp(w, minW, maxW);
  const nh = heightFor(nw, srcAspect);
  const cx = c.x + c.w / 2;
  const cy = c.y + c.h / 2;
  return { x: r6(clamp(cx - nw / 2, 0, 1 - nw)), y: r6(clamp(cy - nh / 2, 0, 1 - nh)), w: r6(nw), h: r6(nh) };
}

export type Corner = "nw" | "ne" | "sw" | "se";

/** Tarik satu sudut sejauh `dx` (pecahan lebar frame); sudut seberangnya tetap. */
export function dragFrameCropCorner(c: FrameCrop, corner: Corner, dx: number, srcAspect: number): FrameCrop {
  const east = corner.includes("e");
  const south = corner.includes("s");
  const [minW, maxW] = widthRange(srcAspect);
  const roomW = east ? 1 - c.x : c.x + c.w;
  const roomH = south ? 1 - c.y : c.y + c.h;
  const nw = clamp(c.w + (east ? dx : -dx), minW, Math.min(maxW, roomW, (roomH * RATIO) / srcAspect));
  const nh = heightFor(nw, srcAspect);
  return {
    x: r6(east ? c.x : c.x + c.w - nw),
    y: r6(south ? c.y : c.y + c.h - nh),
    w: r6(nw),
    h: r6(nh),
  };
}
