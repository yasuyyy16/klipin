"""Jalur crop dinamis 9:16 untuk preset `irl` dan `podcast` (FR-007, ADR-004).

Wajah disampel 5 fps hanya di rentang Klip. Hasilnya posisi kiri jendela crop (piksel
sumber) per sampel, lalu diinterpolasi per frame keluaran dan dikirim ke filter `crop` lewat
`sendcmd` (pan halus, bukan lompatan tiap 200 ms).

- `irl`: target = pusat wajah terbesar; dihaluskan median 1 detik, lalu kecepatan geser
  dibatasi `max_pan_pct_per_s` (default 5% lebar frame per detik).
- `podcast`: target = wajah yang mulutnya paling banyak bergerak, dihitung per sudut kamera sumber
  (`shot_cuts`). Crop langsung pas di frame pertama sudut baru; dalam satu sudut kamera diam selama
  orangnya muat, bergeser halus bila ia pindah, dan memotong ke orang lain paling sering sekali per
  `switch_hold_ms` (1,5 dtk). Tanpa gerak mulut: giliran bicara dari diarization, pembicara yang
  lebih dulu bicara ↔ wajah paling kiri, kecuali `speaker_faces` diberikan.
"""

import itertools
import re
import subprocess
from bisect import bisect_right
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Any

import cv2
import numpy as np
import structlog

from klipin.layout.face_detect import Face
from klipin.media.probe import ffmpeg_bin
from klipin.worker.process import JobCancelled

log = structlog.get_logger(__name__)

SAMPLE_FPS = 5
OUTPUT_FPS = 30
SMOOTH_WINDOW = 5  # sampel (1 detik pada 5 fps)
FRAME_WIDTH = 960
VISUAL_NOISE_FLOOR = 4.0
VISUAL_SWITCH_RATIO = 1.12
VISUAL_SWITCH_MARGIN = 3.0
SHOT_THRESHOLD = 10  # skor `scdet`: ganti kamera podcast 20-24, gerak kamera IRL < 5
SHOT_LEAD_MS = 5  # potong sedikit sebelum frame pertama sudut baru, bukan setelahnya
PAN_DEADZONE = 0.06  # bagian lebar frame: gerak kepala sekecil ini tidak menggeser kamera


@dataclass(frozen=True)
class Turn:
    start_ms: int
    end_ms: int
    speaker: str


@dataclass(frozen=True)
class CropPath:
    """`points`: (t_ms relatif awal Klip, x kiri jendela crop dalam piksel sumber), diinterpolasi.
    Dua titik berjarak 1 ms = potongan langsung."""

    crop_w: int
    crop_h: int
    points: list[tuple[int, int]]

    def x_at(self, t_ms: float) -> float:
        return float(np.interp(t_ms, *zip(*self.points, strict=True)))


def crop_size(src_w: int, src_h: int) -> tuple[int, int]:
    """Jendela 9:16 terbesar (genap) di frame sumber."""
    if src_w / src_h > 9 / 16:
        return max(2, round(src_h * 9 / 16 / 2) * 2), src_h - src_h % 2
    return src_w - src_w % 2, max(2, round(src_w * 16 / 9 / 2) * 2)


def _scan_shots(video: Path, start_ms: int, end_ms: int) -> subprocess.Popen:
    return subprocess.Popen(
        [ffmpeg_bin(), "-hide_banner", "-nostats", "-ss", f"{start_ms / 1000:.3f}",
         "-t", f"{(end_ms - start_ms) / 1000:.3f}", "-i", str(video), "-an", "-sn",
         "-vf", f"scale=128:-2:flags=fast_bilinear,scdet=t={SHOT_THRESHOLD}", "-f", "null", "-"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        text=True, encoding="utf-8", errors="replace")


def _read_shots(scan: subprocess.Popen) -> list[int]:
    _, stderr = scan.communicate()
    if scan.returncode != 0:  # klip tetap bisa dirender, hanya tanpa penyesuaian sudut kamera
        log.warning("deteksi ganti kamera gagal", error=stderr[-300:])
        return []
    return [int(float(t) * 1000) - SHOT_LEAD_MS for t in re.findall(r"lavfi\.scd\.time: ([\d.]+)", stderr)]


def shot_cuts(video: Path, start_ms: int, end_ms: int) -> list[int]:
    """Waktu pergantian kamera di video sumber, relatif awal Klip."""
    return _read_shots(_scan_shots(video, start_ms, end_ms))


def sample_faces(video: Path, start_ms: int, end_ms: int, detect: Callable,
                 should_cancel: Callable[[], bool] | None = None,
                 fps: int = SAMPLE_FPS,
                 frame_width: int = FRAME_WIDTH) -> list[tuple[int, list[Face]]]:
    """Baca rentang Klip berurutan; deteksi wajah tiap 1/fps detik. t relatif awal Klip."""
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        raise RuntimeError("Video sumber tidak bisa dibaca.")
    step = 1000 / fps
    out: list[tuple[int, list[Face]]] = []
    try:
        cap.set(cv2.CAP_PROP_POS_MSEC, start_ms)
        next_t = 0.0
        while next_t <= end_ms - start_ms:
            if should_cancel and should_cancel():
                raise JobCancelled
            if not cap.grab():
                break
            pos = cap.get(cv2.CAP_PROP_POS_MSEC) - start_ms
            if pos + 1 < next_t:
                continue
            ok, frame = cap.retrieve()
            if not ok:
                break
            h, w = frame.shape[:2]
            if w > frame_width:
                frame = cv2.resize(frame, (frame_width, round(h * frame_width / w)),
                                   interpolation=cv2.INTER_AREA)
            out.append((round(next_t), detect(frame)))
            next_t += step
    finally:
        cap.release()
    return out


def _patch(gray: np.ndarray, cx: float, cy: float, w: float, h: float) -> np.ndarray:
    height, width = gray.shape[:2]
    size = (max(2, round(w * width)), max(2, round(h * height)))
    patch = cv2.getRectSubPix(gray, size, (cx * width, cy * height))
    return cv2.resize(patch, (72, 48), interpolation=cv2.INTER_AREA)


def _talk_patches(gray: np.ndarray, face: Face) -> tuple[np.ndarray, np.ndarray]:
    """Potongan mulut dan mata, seukuran relatif terhadap kotak wajah."""
    if face.mouth_box is not None:
        mx, my = (face.mouth_box[0] + face.mouth_box[2]) / 2, (face.mouth_box[1] + face.mouth_box[3]) / 2
    else:
        mx, my = face.cx, face.y + 0.78 * face.h
    w, h = 0.75 * face.w, 0.5 * face.h
    return _patch(gray, mx, my, w, h), _patch(gray, mx, my - 0.42 * face.h, w, h)


def _talk_score(before: tuple[np.ndarray, np.ndarray], now: tuple[np.ndarray, np.ndarray]) -> float:
    """Seberapa berubah bentuk mulut (0-100), dikurangi perubahan di sekitar mata.

    Dicocokkan dengan geseran terbaik, jadi kepala yang bergoyang atau senyum yang diam tidak dikira bicara.
    Selisih piksel mentah hanya benar 48% waktu di podcast asli, cara ini 83% (K-113)."""
    mouth, eyes = (1 - float(np.nan_to_num(cv2.matchTemplate(b, a[8:-8, 12:-12], cv2.TM_CCOEFF_NORMED)).max())
                   for a, b in zip(before, now, strict=True))
    return 100 * max(0.0, mouth - 0.5 * eyes)


def sample_faces_multi_activity(
    video: Path,
    start_ms: int,
    end_ms: int,
    detect: Callable,
    *,
    max_faces: int = 4,
    should_cancel: Callable[[], bool] | None = None,
    fps: int = SAMPLE_FPS,
    frame_width: int = FRAME_WIDTH,
) -> tuple[list[tuple[int, list[Face]]], list[tuple[int, list[tuple[int, float, float]]]]]:
    """Deteksi hingga `max_faces` wajah beserta gerak mulut per slot `(slot_id, cx, act)`."""
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        raise RuntimeError("Video sumber tidak bisa dibaca.")
    step = 1000 / fps
    samples: list[tuple[int, list[Face]]] = []
    multi_activity: list[tuple[int, list[tuple[int, float, float]]]] = []
    slots: dict[int, dict[str, Any]] = {}
    next_slot_id = 0
    try:
        cap.set(cv2.CAP_PROP_POS_MSEC, start_ms)
        next_t = 0.0
        while next_t <= end_ms - start_ms:
            if should_cancel and should_cancel():
                raise JobCancelled
            if not cap.grab():
                break
            pos = cap.get(cv2.CAP_PROP_POS_MSEC) - start_ms
            if pos + 1 < next_t:
                continue
            ok, frame = cap.retrieve()
            if not ok:
                break
            h, w = frame.shape[:2]
            if w > frame_width:
                frame = cv2.resize(
                    frame,
                    (frame_width, round(h * frame_width / w)),
                    interpolation=cv2.INTER_AREA,
                )
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            faces = detect(frame)
            t_ms = max(0, round(pos))
            samples.append((t_ms, faces))

            ranked = sorted(faces, key=lambda f: f.area, reverse=True)[:max_faces]
            pairs: list[tuple[float, int, int]] = []
            for fi, face in enumerate(ranked):
                for sid, st in slots.items():
                    dist = abs(face.cx - float(st["cx"]))
                    if dist <= 0.18:
                        pairs.append((dist, fi, sid))
            pairs.sort(key=lambda item: item[0])

            face_to_slot: dict[int, int] = {}
            used_sids: set[int] = set()
            for _, fi, sid in pairs:
                if fi in face_to_slot or sid in used_sids:
                    continue
                face_to_slot[fi] = sid
                used_sids.add(sid)

            stale_sids = sorted(
                (sid for sid, st in slots.items() if sid not in used_sids and t_ms - int(st["last_t"]) >= 4000),
                key=lambda s: int(slots[s]["last_t"]),
            )
            frame_entries: list[tuple[int, float, float]] = []
            for fi, face in enumerate(ranked):
                if fi in face_to_slot:
                    sid = face_to_slot[fi]
                    before = slots[sid]["patches"]
                elif stale_sids and len(slots) >= max_faces * 2:
                    sid = stale_sids.pop(0)
                    before = None
                else:
                    sid = next_slot_id
                    next_slot_id += 1
                    before = None
                used_sids.add(sid)
                patches = _talk_patches(gray, face)
                act = _talk_score(before, patches) if before is not None else 0.0
                slots[sid] = {"cx": face.cx, "patches": patches, "last_t": t_ms}
                frame_entries.append((sid, face.cx, act))

            multi_activity.append((t_ms, frame_entries))
            next_t += step
    finally:
        cap.release()
    return samples, multi_activity


def _left_for_center(cx: float, src_w: int, crop_w: int) -> float:
    return min(max(0.0, cx * src_w - crop_w / 2), src_w - crop_w)


def _median_smooth(values: list[float], window: int = SMOOTH_WINDOW) -> list[float]:
    half = window // 2
    return [median(values[max(0, i - half):i + half + 1]) for i in range(len(values))]


def irl_path(samples: Sequence[tuple[int, list[Face]]], src_w: int, src_h: int,
             max_pan_pct_per_s: float = 5.0) -> CropPath:
    crop_w, crop_h = crop_size(src_w, src_h)
    targets: list[float] = []
    last = 0.5
    for _, faces in samples:
        if faces:
            last = max(faces, key=lambda f: f.area).cx
        targets.append(last)  # tanpa wajah: tahan posisi terakhir
    if not samples:
        return CropPath(crop_w, crop_h, [(0, round(_left_for_center(0.5, src_w, crop_w)))])
    lefts = [_left_for_center(c, src_w, crop_w) for c in _median_smooth(targets)]
    max_px_per_ms = max_pan_pct_per_s / 100 * src_w / 1000
    x = lefts[0]
    points = [(samples[0][0], round(x))]
    for (t_prev, _), (t, _), target in zip(samples, samples[1:], lefts[1:], strict=False):
        limit = max_px_per_ms * (t - t_prev)
        x += max(-limit, min(limit, target - x))
        points.append((t, round(x)))
    return CropPath(crop_w, crop_h, points)


def anchors_from_regions(regions: Sequence[dict[str, Any]]) -> tuple[float, float] | None:
    """Ambil pusat X `(face_a, face_b)` ternormalisasi jika kedua role tersedia."""
    by_role = {str(r.get("role")): r for r in regions}
    fa = by_role.get("face_a")
    fb = by_role.get("face_b")
    if not fa or not fb:
        return None
    return (float(fa["x"]) + float(fa["w"]) / 2, float(fb["x"]) + float(fb["w"]) / 2)


def _deadzone_lock(values: list[float], deadzone: float = 0.10) -> list[float]:
    """Kunci posisi kamera seperti tripod agar gerak kepala kecil tidak membuat kamera bergeser."""
    if not values:
        return []
    smoothed = _median_smooth(values, window=min(SMOOTH_WINDOW, len(values)))
    locked = float(median(smoothed))
    out: list[float] = []
    for val in smoothed:
        if abs(val - locked) > deadzone:
            locked = val
        out.append(locked)
    return out


def _tracks(
    samples: Sequence[tuple[int, list[Face]]],
    anchors: tuple[float, float] = (0.25, 0.75),
) -> list[list[float]]:
    """Dua jalur wajah (track 0 = anchor a / face_a, track 1 = anchor b / face_b)."""
    pos_a, pos_b = anchors
    out_a, out_b = [], []
    for _, faces in samples:
        two = sorted(sorted(faces, key=lambda f: f.area, reverse=True)[:2], key=lambda f: f.cx)
        if len(two) == 2:
            keep_cost = abs(two[0].cx - pos_a) + abs(two[1].cx - pos_b)
            swap_cost = abs(two[0].cx - pos_b) + abs(two[1].cx - pos_a)
            if keep_cost <= swap_cost:
                pos_a, pos_b = two[0].cx, two[1].cx
            else:
                pos_a, pos_b = two[1].cx, two[0].cx
        elif len(two) == 1:
            if abs(two[0].cx - pos_a) <= abs(two[0].cx - pos_b):
                pos_a = two[0].cx
            else:
                pos_b = two[0].cx
        out_a.append(pos_a)
        out_b.append(pos_b)
    return [_deadzone_lock(out_a), _deadzone_lock(out_b)]


def speaker_at(turns: Sequence[Turn], t_ms: int) -> str | None:
    for turn in turns:
        if turn.start_ms <= t_ms < turn.end_ms:
            return turn.speaker
    return None


def speaker_faces_for_turns(turns: Sequence[Turn]) -> dict[str, int]:
    """Petakan urutan kemunculan pembicara di klip ke track 0 (`face_a`) / 1 (`face_b`)."""
    order: list[str] = []
    for turn in sorted(turns, key=lambda t: t.start_ms):
        if turn.speaker not in order:
            order.append(turn.speaker)
    return {s: i % 2 for i, s in enumerate(order)}


def _mean_smooth(values: list[float], window: int = SMOOTH_WINDOW) -> list[float]:
    half = window // 2
    return [
        sum(values[max(0, i - half):i + half + 1])
        / max(1, min(len(values), i + half + 1) - max(0, i - half))
        for i in range(len(values))
    ]


def _with_cuts(points: list[tuple[int, int]], chosen: list[int],
               at: dict[int, int] | None = None) -> tuple[list[tuple[int, int]], list[int]]:
    """Ganti orang jadi potongan langsung, bukan geseran. `at`: indeks titik → waktu potongan
    (bawaan: waktu titik pertama orang baru)."""
    if at is None:
        at = {i: points[i][0] for i in range(1, len(points)) if chosen[i] != chosen[i - 1]}
    out, out_chosen = points[:1], chosen[:1]
    for i in range(1, len(points)):
        if i in at:
            if at[i] - 1 > out[-1][0]:
                out.append((at[i] - 1, points[i - 1][1]))
                out_chosen.append(chosen[i - 1])
            if at[i] < points[i][0]:
                out.append((at[i], points[i][1]))
                out_chosen.append(chosen[i])
        out.append(points[i])
        out_chosen.append(chosen[i])
    return out, out_chosen


def podcast_path_with_tracks(
    samples: Sequence[tuple[int, list[Face]]],
    turns: Sequence[Turn],
    src_w: int,
    src_h: int,
    switch_hold_ms: int = 1500,
    speaker_faces: dict[str, int] | None = None,
    anchors: tuple[float, float] | None = None,
) -> tuple[CropPath, list[int], str]:
    """Hitung jalur `podcast` beserta track aktif per sampel dan sumber deteksinya."""
    crop_w, crop_h = crop_size(src_w, src_h)
    if not samples:
        return CropPath(crop_w, crop_h, [(0, round(_left_for_center(0.5, src_w, crop_w)))]), [0], "transcript"

    tracks = _tracks(samples, anchors=anchors or (0.25, 0.75))
    if speaker_faces is None:
        speaker_faces = speaker_faces_for_turns(turns)

    current = None
    switched_at = -switch_hold_ms
    points = []
    chosen = []
    for i, (t, _) in enumerate(samples):
        speaker = speaker_at(turns, t)
        wanted = speaker_faces.get(speaker) if speaker else None
        if current is None:
            current = 0 if wanted is None else wanted
            switched_at = t
        elif wanted is not None and wanted != current and t - switched_at >= switch_hold_ms:
            current, switched_at = wanted, t
        chosen.append(current)
        points.append((t, round(_left_for_center(tracks[current][i], src_w, crop_w))))
    points, chosen = _with_cuts(points, chosen)
    return CropPath(crop_w, crop_h, points), chosen, "transcript"


def podcast_path(samples: Sequence[tuple[int, list[Face]]], turns: Sequence[Turn],
                 src_w: int, src_h: int, switch_hold_ms: int = 1500,
                 speaker_faces: dict[str, int] | None = None,
                 anchors: tuple[float, float] | None = None) -> CropPath:
    """`turns` relatif awal Klip. `speaker_faces`: label pembicara → 0 (`face_a`) / 1 (`face_b`)."""
    path, _, _ = podcast_path_with_tracks(
        samples,
        turns,
        src_w,
        src_h,
        switch_hold_ms=switch_hold_ms,
        speaker_faces=speaker_faces,
        anchors=anchors,
    )
    return path


def _follow(values: list[float], window: int) -> list[float]:
    """Posisi kamera untuk satu orang di satu sudut: diam selama ia muat, selain itu geser halus."""
    smoothed = _median_smooth(values)
    middle = float(median(smoothed))
    if max(abs(v - middle) for v in smoothed) <= PAN_DEADZONE:
        return [middle] * len(values)
    locked, steps = smoothed[0], []
    for value in smoothed:
        if abs(value - locked) > PAN_DEADZONE:
            locked = value
        steps.append(locked)
    return _mean_smooth(_mean_smooth(steps, window), window)


def _shot_camera(shot: Sequence[tuple[int, list[tuple[int, float, float]]]], dt_ms: int,
                 switch_hold_ms: int, absent_switch_ms: int) -> tuple[list[float], list[int]]:
    """Posisi kamera (pusat crop, 0-1) dan slot yang diikuti, per sampel, untuk satu sudut kamera.

    Seluruh sudut sudah diketahui, jadi keputusan melihat gerak mulut 1 hold ke depan: tidak ada
    jeda sebelum pindah, dan reaksi singkat orang lain tidak merebut kamera."""
    n = len(shot)
    seen: dict[int, list[tuple[int, float, float]]] = {}
    for i, (_, entries) in enumerate(shot):
        for sid, cx, act in entries:  # sampel pertama dibandingkan dengan sudut sebelumnya: abaikan
            seen.setdefault(sid, []).append((i, cx, act if i else 0.0))
    if not seen:
        return [0.5] * n, [0] * n

    hold = max(1, round(switch_hold_ms / dt_ms))
    camera: dict[int, np.ndarray] = {}
    talk: dict[int, np.ndarray] = {}
    for sid, obs in seen.items():
        index = [i for i, _, _ in obs]
        camera[sid] = np.interp(range(n), index, _follow([cx for _, cx, _ in obs], round(1000 / dt_ms)))
        act = np.zeros(n)
        act[index] = [a for _, _, a in obs]
        total = np.concatenate(([0.0], np.cumsum(act)))
        ahead = np.minimum(np.arange(n), max(0, n - hold))
        until = np.minimum(ahead + hold, n)
        talk[sid] = (total[until] - total[ahead]) / (until - ahead)

    def loudest(candidates: Sequence[int], i: int) -> int:
        """Tanpa gerak mulut yang jelas: wajah terbesar (urutan pertama)."""
        return max(candidates, key=lambda s: talk[s][i] if talk[s][i] >= VISUAL_NOISE_FLOOR else 0.0)

    visible = [[sid for sid, _, _ in entries] for _, entries in shot]
    absent = max(1, round(absent_switch_ms / dt_ms))
    first_seen = next(i for i, here in enumerate(visible) if here)
    current = loudest([sid for here in visible[first_seen:first_seen + absent] for sid in here], first_seen)
    since = 0
    followed: list[int] = []
    for i, here in enumerate(visible):
        if here and not any(current in later for later in visible[i:i + absent]):
            current, since = loudest(here, i), i
        elif current in here and min(i - since, n - i) >= hold:
            best = loudest(here, i)
            if best != current and talk[best][i] >= VISUAL_NOISE_FLOOR and (
                    talk[best][i] > talk[current][i] * VISUAL_SWITCH_RATIO + VISUAL_SWITCH_MARGIN):
                current, since = best, i
        followed.append(current)
    return [float(camera[sid][i]) for i, sid in enumerate(followed)], followed


def auto_podcast_path(
    samples: Sequence[tuple[int, list[Face]]],
    multi_activity: Sequence[tuple[int, list[tuple[int, float, float]]]],
    turns: Sequence[Turn],
    src_w: int,
    src_h: int,
    *,
    switch_hold_ms: int = 1500,
    absent_switch_ms: int = 600,
    shot_cuts: Sequence[int] = (),
) -> tuple[CropPath, list[int], str]:
    """Hitung jalur `podcast` otomatis (1, 2, atau 3+ pembicara) tanpa kotak manual."""
    crop_w, crop_h = crop_size(src_w, src_h)
    if not multi_activity:
        return CropPath(crop_w, crop_h, [(0, round(_left_for_center(0.5, src_w, crop_w)))]), [0], "visual"
    activity = [act for _, entries in multi_activity for _, _, act in entries]
    if max((len(entries) for _, entries in multi_activity), default=0) >= 2 and max(activity) < VISUAL_NOISE_FLOOR:
        return podcast_path_with_tracks(samples, turns, src_w, src_h, switch_hold_ms=switch_hold_ms)

    dt_ms = round(1000 / SAMPLE_FPS)
    centers: list[float] = []
    chosen: list[int] = []
    at: dict[int, int] = {}
    for shot, group in itertools.groupby(multi_activity, key=lambda row: bisect_right(shot_cuts, row[0])):
        if centers:
            at[len(centers)] = shot_cuts[shot - 1]
        xs, followed = _shot_camera(list(group), dt_ms, switch_hold_ms, absent_switch_ms)
        for i in range(1, len(xs)):
            if followed[i] != followed[i - 1]:
                at[len(centers) + i] = multi_activity[len(centers) + i][0]
        centers += xs
        chosen += followed
    points = [(t, round(_left_for_center(c, src_w, crop_w)))
              for (t, _), c in zip(multi_activity, centers, strict=True)]
    points, chosen = _with_cuts(points, chosen, at)
    return CropPath(crop_w, crop_h, points), chosen, "visual"


def analyze_podcast(
    video: Path,
    start_ms: int,
    end_ms: int,
    detect: Callable,
    turns: Sequence[Turn],
    src_w: int,
    src_h: int,
    *,
    switch_hold_ms: int = 1500,
    should_cancel: Callable[[], bool] | None = None,
) -> tuple[list[tuple[int, list[Face]]], CropPath, list[int], str]:
    """Baca rentang Klip dan hitung jalurnya. Dipakai render dan pratinjau supaya hasilnya sama."""
    scan = _scan_shots(video, start_ms, end_ms)  # berjalan selagi wajah dideteksi
    try:
        samples, activity = sample_faces_multi_activity(video, start_ms, end_ms, detect, should_cancel=should_cancel)
    except BaseException:
        scan.kill()
        scan.communicate()
        raise
    path, chosen, source = auto_podcast_path(samples, activity, turns, src_w, src_h,
                                             switch_hold_ms=switch_hold_ms, shot_cuts=_read_shots(scan))
    return samples, path, chosen, source


def cuts(path: CropPath, min_jump_px: int) -> list[int]:
    """Waktu (ms) ketika jendela crop melompat ≥ `min_jump_px` (perpindahan wajah)."""
    return [t1 for (_, x0), (t1, x1) in zip(path.points, path.points[1:], strict=False)
            if abs(x1 - x0) >= min_jump_px]


def sendcmd_text(path: CropPath, duration_ms: int, fps: int = OUTPUT_FPS) -> str:
    """Satu perintah `crop x` per frame keluaran, ditambah tepat di tiap titik jalur: frame sumber
    tidak selalu sejajar dengan frame keluaran, jadi potongan bisa telat satu frame."""
    frames = max(1, round(duration_ms * fps / 1000))
    times = sorted({n * 1000 / fps for n in range(frames)} | {t for t, _ in path.points if 0 < t < duration_ms})
    xs = np.interp(times, *zip(*path.points, strict=True))
    return "\n".join(f"{t / 1000:.4f} crop x {round(x / 2) * 2};" for t, x in zip(times, xs, strict=True)) + "\n"


def _escape_filter_path(path: Path) -> str:
    return str(path).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def filter_for_path(path: CropPath, cmd_file: Path, out_w: int = 1080, out_h: int = 1920) -> str:
    """Filtergraph `[0:v] → [vout]` untuk jalur crop (file perintah dari `sendcmd_text`)."""
    x0 = round(path.points[0][1] / 2) * 2
    return (f"[0:v]sendcmd=f='{_escape_filter_path(cmd_file)}',"
            f"crop={path.crop_w}:{path.crop_h}:{x0},"  # y default: tengah
            f"scale={out_w}:{out_h}:flags=lanczos,setsar=1[vout]")
