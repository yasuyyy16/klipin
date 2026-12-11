// Pratinjau subtitle meniru render libass (`backend/klipin/subtitles/ass.py`) di kanvas render
// (1080x1920, atau 1920x1080 untuk Klip 16:9; ukuran font tidak diskalakan antarkanvas).

export const ASS_PLAY_RES_X = 1080;
export const ASS_PLAY_RES_Y = 1920;
/** Sama dengan `MARGIN_X` di ass.py: lebar bungkus baris = 1080 - 2 x 86 px. */
export const ASS_MARGIN_X = 86;
/** Lebar bungkus baris (% lebar kanvas) = lebar kanvas - 2 x 86 px. */
export function wrapWidthPct(canvasW: number = ASS_PLAY_RES_X): number {
  return ((canvasW - 2 * ASS_MARGIN_X) / canvasW) * 100;
}
export const WRAP_WIDTH_PCT = wrapWidthPct();

// libass memperlakukan ukuran font sebagai tinggi usWinAscent + usWinDescent, bukan ukuran em
// seperti CSS. Nilai Montserrat dari fonts/Montserrat.ttf (unitsPerEm 1000, win 1109 + 453).
const WIN_HEIGHT_EM: Record<string, number> = { montserrat: 1.562 };

/** Tinggi win font dalam satuan em; font lain diukur lewat `measured` (perkiraan dari browser). */
export function winHeightEm(fontFamily: string, measured?: number | null): number {
  const known = WIN_HEIGHT_EM[fontFamily.trim().toLowerCase()];
  if (known) return known;
  return measured && measured > 0.5 && measured < 3 ? measured : 1;
}

/**
 * Perkiraan tinggi font (em) dari browser untuk font di luar tabel. Browser hanya memberi metrik
 * hhea, bukan win; untuk banyak font sistem (mis. Arial) keduanya sama, untuk sebagian tidak.
 */
export function measureFontHeightEm(fontFamily: string): number | null {
  if (WIN_HEIGHT_EM[fontFamily.trim().toLowerCase()] || typeof document === "undefined") return null;
  const ctx = document.createElement("canvas").getContext("2d");
  if (!ctx) return null;
  ctx.font = `700 100px "${fontFamily}"`;
  const m = ctx.measureText("Hg");
  const height = m.fontBoundingBoxAscent + m.fontBoundingBoxDescent;
  return Number.isFinite(height) && height > 0 ? height / 100 : null;
}

/** Ukuran font CSS (px) yang setara `font_size` ASS pada pratinjau setinggi `frameHeight`. */
export function previewFontPx(
  assFontSize: number, frameHeight: number, winEm: number, canvasH: number = ASS_PLAY_RES_Y,
): number {
  // tanpa batas minimum: di pratinjau kecil teks tetap sebanding dengan hasil render
  return (assFontSize / canvasH) * frameHeight / winEm;
}

/**
 * Outline libass (`outline_width` px di kanvas setinggi `canvasH`, ScaledBorderAndShadow) sebagai
 * cincin text-shadow 16 arah tanpa blur. Render memakai `shadow=0`, jadi tidak ada bayangan jatuh.
 */
export function outlineShadow(
  color: string, outlineWidth: number, frameHeight: number, canvasH: number = ASS_PLAY_RES_Y,
): string | undefined {
  const r = (outlineWidth / canvasH) * frameHeight;
  if (r <= 0) return undefined;
  const steps = 16;
  const ring: string[] = [];
  for (let i = 0; i < steps; i++) {
    const a = (2 * Math.PI * i) / steps;
    ring.push(`${(Math.cos(a) * r).toFixed(2)}px ${(Math.sin(a) * r).toFixed(2)}px 0 ${color}`);
  }
  return ring.join(", ");
}
