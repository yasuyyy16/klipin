"""Saran Preset Layout + Region Cam dari wajah per sampel frame (FR-006, ADR-004).

Aturan (FR-006):
- Tanpa wajah di ≥ 90% sampel → `center_crop`, tanpa region.
- ≥ 2 wajah sekaligus di ≥ 50% sampel berwajah dan keduanya stabil → `podcast`; `face_a`
  (kiri), `face_b` (kanan).
- Wajah utama (per sampel, yang terdekat ke posisi terpadat) stabil dan kecil (< 25% luas), sumber tidak tegak →
  `gaming`; `cam` = kotak panel facecam (kotak wajah diperluas ke tepi panel yang konsisten
  antar-frame), `content` = sisi frame di luar kolom cam.
- Selain itu (wajah besar dan/atau bergerak) → `irl` (crop dinamis dihitung saat render).

"Stabil" = cukup banyak pusat wajah berada ≤ 4% frame dari mediannya (kelompok selebar ≤ 8%).
Diukur sebagai proporsi, bukan rentang max–min, karena satu deteksi nyasar (wajah karakter
game, orang lewat) sudah cukup melebarkan rentang (kalibrasi T-062, keputusan #86). Untuk `gaming`
diukur per potongan ±5 menit karena facecam bisa pindah tempat di tengah stream; posisi cam yang
berlaku di rentang Klip dicari lagi oleh `local_cam` (keputusan #102).
"""

from collections.abc import Callable
from dataclasses import dataclass, field
from statistics import median

import cv2
import numpy as np

from klipin.layout.face_detect import Face

NO_FACE_MAX_RATIO = 0.10  # wajah di < 10% sampel = "tidak ada wajah di ≥ 90% sampel"
MULTI_FACE_MIN_RATIO = 0.5
STABLE_RADIUS = 0.04
STABLE_CHUNK = 30  # sampel per potongan (±5 menit pada 1 sampel per 10 detik)
STABLE_SHARE = 0.7  # gaming: proporsi wajah utama di dekat median
PAIR_STABLE_SHARE = 0.4  # podcast: proporsi minimal untuk wajah kiri dan kanan
SMALL_FACE_AREA = 0.25
EDGE_MIN_RATIO = 2.0  # sisi terlemah panel minimal 2× rata-rata gradien frame
PEAKS_PER_SIDE = 6
SEARCH_FACTOR = 1.5  # cari tepi panel sampai 1,5× ukuran wajah dari tepi wajah
FALLBACK_PAD = 0.5  # bila tepi panel tidak jelas: wajah + 50% tingginya di atas dan bawah
# Panel facecam minimal 2× lebar dan 1,5× tinggi wajah; lebih kecil = garis tepi kepala
PANEL_MIN_W, PANEL_MIN_H = 2.0, 1.5
CAM_ASPECT = 1080 / 672  # panel cam preset Gaming pada `cam_height_pct` bawaan (35%)
LOCAL_MIN_FACES = 3  # sampel berwajah minimal untuk memindahkan region cam sebuah Klip
FACE_PAD = 0.3  # region face_a/face_b: wajah + 30% di tiap sisi
MIN_REGION = 0.05  # CHECK cam_regions.w/h ≥ 0,05
MSG_NO_FACE = "Wajah tidak terdeteksi. Tandai area kamera manual jika ada."


@dataclass(frozen=True)
class Region:
    role: str
    x: float
    y: float
    w: float
    h: float
    confidence: float | None


@dataclass
class Suggestion:
    preset: str
    regions: list[Region] = field(default_factory=list)
    message: str | None = None
    stats: dict = field(default_factory=dict)


def _clamp_box(x0: float, y0: float, x1: float, y1: float) -> tuple[float, float, float, float]:
    x0, y0 = max(0.0, x0), max(0.0, y0)
    x1, y1 = min(1.0, x1), min(1.0, y1)
    if x1 - x0 < MIN_REGION:
        x1 = min(1.0, x0 + MIN_REGION)
        x0 = x1 - MIN_REGION
    if y1 - y0 < MIN_REGION:
        y1 = min(1.0, y0 + MIN_REGION)
        y0 = y1 - MIN_REGION
    return round(x0, 6), round(y0, 6), round(x1 - x0, 6), round(y1 - y0, 6)


def _padded(face_box: tuple[float, float, float, float], pad: float, role: str,
            confidence: float) -> Region:
    x0, y0, x1, y1 = face_box
    w, h = x1 - x0, y1 - y0
    return Region(role, *_clamp_box(x0 - pad * w, y0 - pad * h, x1 + pad * w, y1 + pad * h),
                  confidence)


def _median_box(faces: list[Face]) -> tuple[float, float, float, float]:
    return (median(f.x for f in faces), median(f.y for f in faces),
            median(f.x + f.w for f in faces), median(f.y + f.h for f in faces))


def _near_median(faces: list[Face], check_y: bool = True) -> list[Face]:
    mx, my = median(f.cx for f in faces), median(f.cy for f in faces)
    return [f for f in faces if abs(f.cx - mx) <= STABLE_RADIUS
            and (not check_y or abs(f.cy - my) <= STABLE_RADIUS)]


def _densest(faces: list[Face]) -> tuple[float, float]:
    """Pusat wajah dengan tetangga ≤ 4% frame terbanyak."""
    pts = np.array([(f.cx, f.cy) for f in faces])
    # Satu baris per wajah, bukan matriks n×n: IRL ramai bisa ribuan wajah.
    density = [int(np.count_nonzero(np.abs(pts - p).max(axis=1) <= STABLE_RADIUS)) for p in pts]
    x, y = pts[int(np.argmax(density))]
    return float(x), float(y)


def _main_faces(with_face: list[list[Face]]) -> list[Face]:
    """Per sampel, wajah terdekat ke posisi terpadat (`_densest`).
    Bukan wajah terbesar: wajah karakter saat cutscene game sering lebih besar dari facecam
    (putaran 2 T-062, keputusan #88)."""
    ax, ay = _densest([f for faces in with_face for f in faces])
    return [min(faces, key=lambda f: (f.cx - ax) ** 2 + (f.cy - ay) ** 2) for faces in with_face]


def _stable_share(with_face: list[list[Face]]) -> float:
    near = 0
    for i in range(0, len(with_face), STABLE_CHUNK):
        near += len(_near_median(_main_faces(with_face[i:i + STABLE_CHUNK])))
    return near / len(with_face)


def _peaks(profile: np.ndarray, lo: float, hi: float, k: int = PEAKS_PER_SIDE) -> list[int]:
    """Indeks k puncak terkuat di [lo, hi] (jarak antar-puncak ≥ 4 px)."""
    lo_i, hi_i = max(0, int(lo)), min(len(profile) - 1, int(hi))
    if hi_i <= lo_i:
        return []
    picked: list[int] = []
    for i in np.argsort(profile[lo_i:hi_i + 1])[::-1]:
        idx = lo_i + int(i)
        if all(abs(idx - p) >= 4 for p in picked):
            picked.append(idx)
            if len(picked) == k:
                break
    return picked


def _cam_around(face_box: tuple[float, float, float, float], confidence: float,
                frame_aspect: float) -> Region:
    """Facecam tanpa bingkai (chroma key): wajah + ruang atas-bawah, selebar rasio panel cam.

    Digeser masuk ke frame, bukan dipangkas, supaya rasionya tetap dan kepala tidak terpotong."""
    x0, y0, x1, y1 = face_box
    h = min(1.0, max(MIN_REGION, (y1 - y0) * (1 + 2 * FALLBACK_PAD)))
    w = h * CAM_ASPECT / frame_aspect
    if w > 1:
        w, h = 1.0, frame_aspect / CAM_ASPECT
    x = min(max(0.0, (x0 + x1 - w) / 2), 1 - w)
    y = min(max(0.0, (y0 + y1 - h) / 2), 1 - h)
    return Region("cam", round(x, 6), round(y, 6), round(w, 6), round(h, 6), confidence)


def cam_panel(frames_gray: list[np.ndarray], face_box: tuple[float, float, float, float],
              confidence: float) -> Region:
    """Perluas kotak wajah ke tepi panel facecam: tepi overlay statis tetap kuat setelah
    gradien dirata-rata antar-frame, sedangkan tepi gameplay yang bergerak memudar."""
    if not frames_gray:
        return _cam_around(face_box, confidence, 16 / 9)
    stack = [g.astype(np.float32) for g in frames_gray]
    ev = np.mean([np.abs(cv2.Sobel(g, cv2.CV_32F, 1, 0, ksize=3)) for g in stack], axis=0)
    eh = np.mean([np.abs(cv2.Sobel(g, cv2.CV_32F, 0, 1, ksize=3)) for g in stack], axis=0)
    height, width = stack[0].shape
    fx0, fy0, fx1, fy1 = (face_box[0] * width, face_box[1] * height,
                          face_box[2] * width, face_box[3] * height)
    fw, fh = fx1 - fx0, fy1 - fy0
    pad_x, pad_y = FALLBACK_PAD * fw, FALLBACK_PAD * fh
    ev_ref, eh_ref = float(np.mean(ev)) + 1e-6, float(np.mean(eh)) + 1e-6

    # Kandidat tiap sisi: puncak gradien di dekat wajah + posisi cadangan (`FALLBACK_PAD`) +
    # tepi frame. Garis gameplay statis bisa jadi puncak di satu sisi, tetapi jarang membentuk
    # persegi panjang yang keempat sisinya kuat — itu ciri panel facecam.
    rows = slice(int(max(0, fy0 - 0.5 * fh)), int(min(height, fy1 + 0.5 * fh)))
    cols = slice(int(max(0, fx0 - 0.5 * fw)), int(min(width, fx1 + 0.5 * fw)))
    col_profile, row_profile = ev[rows].mean(axis=0), eh[:, cols].mean(axis=1)
    lefts = _peaks(col_profile, fx0 - SEARCH_FACTOR * fw, fx0 - 2) + [max(0, int(fx0 - pad_x)), 0]
    rights = ([p + 1 for p in _peaks(col_profile, fx1 + 2, fx1 + SEARCH_FACTOR * fw)]
              + [min(width, int(fx1 + pad_x)), width])
    tops = _peaks(row_profile, fy0 - SEARCH_FACTOR * fh, fy0 - 2) + [max(0, int(fy0 - pad_y)), 0]
    bottoms = ([p + 1 for p in _peaks(row_profile, fy1 + 2, fy1 + SEARCH_FACTOR * fh)]
               + [min(height, int(fy1 + pad_y)), height])

    def side_v(x: int, t: int, b: int) -> float:
        if x <= 0 or x >= width:
            return EDGE_MIN_RATIO  # tepi frame: dianggap batas yang wajar
        return float(np.mean(ev[t:b, min(x, width - 1)])) / ev_ref

    def side_h(y: int, left: int, right: int) -> float:
        if y <= 0 or y >= height:
            return EDGE_MIN_RATIO
        return float(np.mean(eh[min(y, height - 1), left:right])) / eh_ref

    best, best_score = None, -1.0
    for left in set(lefts):
        for right in set(rights):
            if right - left < max(MIN_REGION * width, PANEL_MIN_W * fw):
                continue
            for top in set(tops):
                for bottom in set(bottoms):
                    if bottom - top < max(MIN_REGION * height, PANEL_MIN_H * fh):
                        continue
                    # Sisi terlemah yang menentukan: satu garis gameplay yang sangat kuat
                    # tidak boleh menutupi sisi lain yang lemah.
                    score = min(side_v(left, top, bottom), side_v(right - 1, top, bottom),
                                side_h(top, left, right), side_h(bottom - 1, left, right))
                    if score > best_score:
                        best, best_score = (left, top, right, bottom), score
    if best is None or best_score < EDGE_MIN_RATIO:
        return _cam_around(face_box, confidence, width / height)
    left, top, right, bottom = best
    return Region("cam", *_clamp_box(left / width, top / height, right / width, bottom / height),
                  confidence)


def content_beside(cam: Region) -> Region:
    """Area konten = bagian di luar kolom cam yang paling dekat ke tengah frame, lebar ≥ 50%;
    bila tidak muat, seluruh frame."""
    right_edge = cam.x + cam.w
    if cam.x >= 0.5:
        left = min(1 - cam.x, cam.x - 0.5)
        return Region("content", round(left, 6), 0.0, round(cam.x - left, 6), 1.0, None)
    if 1 - right_edge >= 0.5:
        right = max(1 - right_edge, right_edge + 0.5)
        return Region("content", round(right_edge, 6), 0.0, round(right - right_edge, 6), 1.0, None)
    return Region("content", 0.0, 0.0, 1.0, 1.0, None)


def _inside(f: Face, r: Region) -> bool:
    return r.x <= f.x and r.y <= f.y and f.x + f.w <= r.x + r.w and f.y + f.h <= r.y + r.h


def local_cam(samples: list[list[Face]], stream_cam: Region | None,
              load_frames: Callable[[], list[np.ndarray]] = list) -> list[Region] | None:
    """Region cam + konten untuk sampel di sekitar Klip; None bila region stream masih tepat
    (berisi wajah di ≥ 50% sampel) atau posisinya tidak bisa dipastikan."""
    with_face = [faces for faces in samples if faces]
    if len(with_face) < LOCAL_MIN_FACES:
        return None
    # Semua wajah, bukan hanya yang utama: poster game bisa lebih diam daripada streamer.
    if stream_cam and 2 * sum(any(_inside(f, stream_cam) for f in faces)
                              for faces in with_face) >= len(with_face):
        return None
    main = _main_faces(with_face)
    stable = _near_median(main)
    box = _median_box(stable or main)
    if len(stable) < LOCAL_MIN_FACES or len(stable) < STABLE_SHARE * len(main):
        return None
    cam = cam_panel(load_frames(), box, round(len(with_face) / len(samples), 3))
    return [cam, content_beside(cam)]


def suggest(samples: list[list[Face]],
            load_frames: Callable[[], list[np.ndarray]] = list,
            portrait: bool = False) -> Suggestion:
    """`load_frames` (frame abu-abu) hanya dipanggil bila perlu mencari tepi panel cam.
    `portrait`: sumber sudah tegak, jadi tidak ada kolom gameplay di samping cam."""
    total = len(samples)
    with_face = [faces for faces in samples if faces]
    stats: dict = {"samples": total, "with_face": len(with_face)}
    if total == 0 or len(with_face) < NO_FACE_MAX_RATIO * total:
        return Suggestion("center_crop", message=MSG_NO_FACE, stats=stats)
    presence = len(with_face) / total

    multi = [sorted(faces, key=lambda f: f.area, reverse=True)[:2] for faces in with_face
             if len(faces) >= 2]
    stats["multi_face"] = len(multi)
    if len(multi) >= MULTI_FACE_MIN_RATIO * len(with_face):
        lefts = [min(pair, key=lambda f: f.cx) for pair in multi]
        rights = [max(pair, key=lambda f: f.cx) for pair in multi]
        # Hanya posisi horizontal: kamera podcast yang berganti sudut menggeser wajah ke atas/bawah.
        stable_l, stable_r = _near_median(lefts, False), _near_median(rights, False)
        pair_share = min(len(stable_l), len(stable_r)) / len(multi)
        stats["pair_stable"] = round(pair_share, 3)
        if pair_share >= PAIR_STABLE_SHARE:
            conf = round(len(multi) / total, 3)
            return Suggestion("podcast",
                              [_padded(_median_box(stable_l), FACE_PAD, "face_a", conf),
                               _padded(_median_box(stable_r), FACE_PAD, "face_b", conf)],
                              stats=stats)

    main = _main_faces(with_face)
    share = _stable_share(with_face)
    area = median(f.area for f in main)
    stats.update(stable=round(share, 3), face_area=round(area, 4))
    if share >= STABLE_SHARE and area < SMALL_FACE_AREA and not portrait:
        # Bukan median semua sampel: facecam yang berpindah membuat median jatuh di antaranya.
        ax, ay = _densest(main)
        usual = [f for f in main if max(abs(f.cx - ax), abs(f.cy - ay)) <= STABLE_RADIUS]
        cam = cam_panel(load_frames(), _median_box(usual), round(presence, 3))
        return Suggestion("gaming", [cam, content_beside(cam)], stats=stats)
    return Suggestion("irl", stats=stats)


def iou(a: Region, b: Region) -> float:
    iw = max(0.0, min(a.x + a.w, b.x + b.w) - max(a.x, b.x))
    ih = max(0.0, min(a.y + a.h, b.y + b.h) - max(a.y, b.y))
    inter = iw * ih
    union = a.w * a.h + b.w * b.h - inter
    return inter / union if union > 0 else 0.0
