"""Area tampil Klip 16:9 (FR-031, keputusan #87): satu kotak pecahan 0–1 dari frame sumber.

`None` = seluruh frame. Rasio 16:9 diukur dalam piksel sumber, jadi hanya bisa dicek bila
ukuran sumber diketahui; Mode Ringan baru tahu ukurannya saat render, dan `fit` memaskannya.
"""

from collections.abc import Mapping

RATIO = 16 / 9
MIN_SIZE = 0.05
RATIO_TOLERANCE = 0.02
EPS = 1e-6

MSG_OUTSIDE = "Area tampil harus berada di dalam frame video."
MSG_SMALL = "Area tampil terlalu kecil (minimal 5% lebar dan tinggi frame)."
MSG_RATIO = "Area tampil harus berasio 16:9."


def check(crop: Mapping[str, float] | None, src_w: int | None, src_h: int | None) -> str | None:
    """Pesan kesalahan untuk Pengguna, atau None bila valid."""
    if crop is None:
        return None
    x, y, w, h = (float(crop[k]) for k in ("x", "y", "w", "h"))
    if w < MIN_SIZE or h < MIN_SIZE:
        return MSG_SMALL
    if x < 0 or y < 0 or x + w > 1 + EPS or y + h > 1 + EPS:
        return MSG_OUTSIDE
    if src_w and src_h and abs((w * src_w) / (h * src_h) / RATIO - 1) > RATIO_TOLERANCE:
        return MSG_RATIO
    return None


def fit(crop: Mapping[str, float] | None, src_w: int, src_h: int) -> dict[str, float]:
    """Kotak 16:9 tepat di dalam `crop` (atau seluruh frame), titik tengah sama bila muat."""
    if crop is None:
        cx, cy, cw, ch = src_w / 2, src_h / 2, float(src_w), float(src_h)
    else:
        cw, ch = float(crop["w"]) * src_w, float(crop["h"]) * src_h
        cx, cy = float(crop["x"]) * src_w + cw / 2, float(crop["y"]) * src_h + ch / 2
    if cw / ch > RATIO:
        cw = ch * RATIO
    else:
        ch = cw / RATIO
    scale = min(1.0, src_w / cw, src_h / ch)
    cw, ch = cw * scale, ch * scale
    # pusat dekat tepi: geser seperlunya agar tetap di dalam frame
    x0 = min(max(cx - cw / 2, 0.0), src_w - cw)
    y0 = min(max(cy - ch / 2, 0.0), src_h - ch)
    return {"x": round(x0 / src_w, 6), "y": round(y0 / src_h, 6),
            "w": round(cw / src_w, 6), "h": round(ch / src_h, 6)}
