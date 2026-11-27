"""Jalur crop dinamis 9:16 untuk preset `irl` dan `podcast` (FR-007, ADR-004).

Wajah disampel 5 fps hanya di rentang Klip. Hasilnya posisi kiri jendela crop (piksel
sumber) per sampel, lalu diinterpolasi per frame keluaran dan dikirim ke filter `crop` lewat
`sendcmd` (pan halus, bukan lompatan tiap 200 ms).

- `irl`: target = pusat wajah terbesar; dihaluskan median 1 detik, lalu kecepatan geser
  dibatasi `max_pan_pct_per_s` (default 5% lebar frame per detik).
- `podcast`: target = wajah pembicara aktif (giliran bicara dari diarization). Crop berpindah
  dengan potongan langsung, tetapi tidak lebih sering dari sekali per `switch_hold_ms` (1,5 dtk).
  Pemetaan pembicara → wajah: pembicara yang lebih dulu bicara ↔ wajah paling kiri (urutan
  posisi), kecuali `speaker_faces` diberikan.
"""

import itertools
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path
from statistics import median
from typing import Any

import cv2
import numpy as np

from klipin.layout.face_detect import Face
from klipin.worker.process import JobCancelled

SAMPLE_FPS = 5
OUTPUT_FPS = 30
SMOOTH_WINDOW = 5  # sampel (1 detik pada 5 fps)
FRAME_WIDTH = 960
VISUAL_NOISE_FLOOR = 4.0
VISUAL_SWITCH_RATIO = 1.12
VISUAL_SWITCH_MARGIN = 0.8


@dataclass(frozen=True)
class Turn:
    start_ms: int
    end_ms: int
    speaker: str


@dataclass(frozen=True)
class CropPath:
    """`points`: (t_ms relatif awal Klip, x kiri jendela crop dalam piksel sumber)."""

    crop_w: int
    crop_h: int
    points: list[tuple[int, int]]

    def x_at(self, t_ms: float) -> float:
        pts = self.points
        if t_ms <= pts[0][0]:
            return pts[0][1]
        for (t0, x0), (t1, x1) in itertools.pairwise(pts):
            if t_ms <= t1:
                return x0 if t1 == t0 else x0 + (x1 - x0) * (t_ms - t0) / (t1 - t0)
        return pts[-1][1]


def crop_size(src_w: int, src_h: int) -> tuple[int, int]:
    """Jendela 9:16 terbesar (genap) di frame sumber."""
    if src_w / src_h > 9 / 16:
        return max(2, round(src_h * 9 / 16 / 2) * 2), src_h - src_h % 2
    return src_w - src_w % 2, max(2, round(src_w * 16 / 9 / 2) * 2)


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


def _mouth_patch(gray: np.ndarray, face: Face) -> np.ndarray | None:
    """Ambil potongan area mulut ternormalisasi rata-rata untuk deteksi gerak bicara."""
    h, w = gray.shape[:2]
    if face.mouth_box is not None:
        mx0, my0, mx1, my1 = face.mouth_box
    else:
        mx0, my0 = face.x + 0.22 * face.w, face.y + 0.62 * face.h
        mx1, my1 = face.x + 0.78 * face.w, face.y + 0.94 * face.h
    x0 = max(0, min(w - 1, int(mx0 * w)))
    y0 = max(0, min(h - 1, int(my0 * h)))
    x1 = max(x0 + 1, min(w, int(mx1 * w)))
    y1 = max(y0 + 1, min(h, int(my1 * h)))
    patch = gray[y0:y1, x0:x1]
    if patch.size == 0:
        return None
    resized = cv2.resize(patch, (32, 24), interpolation=cv2.INTER_AREA).astype(np.float32)
    return resized - float(resized.mean())


def _match_two_faces(
    faces: Sequence[Face],
    pos_a: float,
    pos_b: float,
) -> tuple[Face | None, Face | None, float, float]:
    two = sorted(sorted(faces, key=lambda f: f.area, reverse=True)[:2], key=lambda f: f.cx)
    if len(two) == 2:
        keep_cost = abs(two[0].cx - pos_a) + abs(two[1].cx - pos_b)
        swap_cost = abs(two[0].cx - pos_b) + abs(two[1].cx - pos_a)
        if keep_cost <= swap_cost:
            return two[0], two[1], two[0].cx, two[1].cx
        return two[1], two[0], two[1].cx, two[0].cx
    if len(two) == 1:
        if abs(two[0].cx - pos_a) <= abs(two[0].cx - pos_b):
            return two[0], None, two[0].cx, pos_b
        return None, two[0], pos_a, two[0].cx
    return None, None, pos_a, pos_b


def sample_faces_with_activity(
    video: Path,
    start_ms: int,
    end_ms: int,
    detect: Callable,
    *,
    anchors: tuple[float, float] = (0.25, 0.75),
    should_cancel: Callable[[], bool] | None = None,
    fps: int = SAMPLE_FPS,
    frame_width: int = FRAME_WIDTH,
) -> tuple[list[tuple[int, list[Face]]], list[tuple[int, float, float]]]:
    """Deteksi wajah beserta skor gerak mulut per track `(t_ms, act_a, act_b)`."""
    cap = cv2.VideoCapture(str(video))
    if not cap.isOpened():
        raise RuntimeError("Video sumber tidak bisa dibaca.")
    step = 1000 / fps
    samples: list[tuple[int, list[Face]]] = []
    activity: list[tuple[int, float, float]] = []
    pos_a, pos_b = anchors
    prev_a: np.ndarray | None = None
    prev_b: np.ndarray | None = None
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
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            faces = detect(frame)
            t_ms = round(next_t)
            samples.append((t_ms, faces))
            fa, fb, pos_a, pos_b = _match_two_faces(faces, pos_a, pos_b)
            ma = _mouth_patch(gray, fa) if fa is not None else None
            mb = _mouth_patch(gray, fb) if fb is not None else None
            act_a = float(np.mean(np.abs(ma - prev_a))) if ma is not None and prev_a is not None else 0.0
            act_b = float(np.mean(np.abs(mb - prev_b))) if mb is not None and prev_b is not None else 0.0
            if ma is not None:
                prev_a = ma
            if mb is not None:
                prev_b = mb
            activity.append((t_ms, act_a, act_b))
            next_t += step
    finally:
        cap.release()
    return samples, activity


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
            t_ms = round(next_t)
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
                    prev_mouth = slots[sid]["prev_mouth"]
                elif stale_sids and len(slots) >= max_faces * 2:
                    sid = stale_sids.pop(0)
                    prev_mouth = None
                else:
                    sid = next_slot_id
                    next_slot_id += 1
                    prev_mouth = None
                used_sids.add(sid)
                mouth = _mouth_patch(gray, face)
                act = float(np.mean(np.abs(mouth - prev_mouth))) if mouth is not None and prev_mouth is not None else 0.0
                slots[sid] = {
                    "cx": face.cx,
                    "prev_mouth": mouth if mouth is not None else prev_mouth,
                    "last_t": t_ms,
                }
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


def podcast_path_with_tracks(
    samples: Sequence[tuple[int, list[Face]]],
    turns: Sequence[Turn],
    src_w: int,
    src_h: int,
    switch_hold_ms: int = 1500,
    speaker_faces: dict[str, int] | None = None,
    anchors: tuple[float, float] | None = None,
    visual_activity: Sequence[tuple[int, float, float]] | None = None,
) -> tuple[CropPath, list[int], str]:
    """Hitung jalur `podcast` beserta track aktif per sampel dan sumber deteksinya."""
    crop_w, crop_h = crop_size(src_w, src_h)
    if not samples:
        return CropPath(crop_w, crop_h, [(0, round(_left_for_center(0.5, src_w, crop_w)))]), [0], "transcript"

    tracks = _tracks(samples, anchors=anchors or (0.25, 0.75))
    has_visual = bool(
        speaker_faces is None
        and visual_activity is not None
        and len(visual_activity) == len(samples)
        and max(max(a, b) for _, a, b in visual_activity) >= VISUAL_NOISE_FLOOR
    )

    if has_visual and visual_activity is not None:
        dt_ms = (
            max(100, samples[1][0] - samples[0][0])
            if len(samples) >= 2
            else round(1000 / SAMPLE_FPS)
        )
        win = max(3, round(1000 / dt_ms))
        if win % 2 == 0:
            win += 1
        smooth_a = _mean_smooth([float(a) for _, a, _ in visual_activity], win)
        smooth_b = _mean_smooth([float(b) for _, _, b in visual_activity], win)

        current: int | None = None
        for sa, sb in zip(smooth_a, smooth_b, strict=False):
            if max(sa, sb) >= VISUAL_NOISE_FLOOR:
                current = 1 if sb > sa else 0
                break
        if current is None:
            current = 0
        switched_at = samples[0][0]
        points: list[tuple[int, int]] = []
        chosen: list[int] = []
        for i, (t, _) in enumerate(samples):
            sa, sb = smooth_a[i], smooth_b[i]
            if t - switched_at >= switch_hold_ms:
                if (
                    current == 0
                    and sb >= VISUAL_NOISE_FLOOR
                    and sb > sa * VISUAL_SWITCH_RATIO + VISUAL_SWITCH_MARGIN
                ):
                    current, switched_at = 1, t
                elif (
                    current == 1
                    and sa >= VISUAL_NOISE_FLOOR
                    and sa > sb * VISUAL_SWITCH_RATIO + VISUAL_SWITCH_MARGIN
                ):
                    current, switched_at = 0, t
            chosen.append(current)
            points.append((t, round(_left_for_center(tracks[current][i], src_w, crop_w))))
        return CropPath(crop_w, crop_h, points), chosen, "visual"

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
    return CropPath(crop_w, crop_h, points), chosen, "transcript"


def podcast_path(samples: Sequence[tuple[int, list[Face]]], turns: Sequence[Turn],
                 src_w: int, src_h: int, switch_hold_ms: int = 1500,
                 speaker_faces: dict[str, int] | None = None,
                 anchors: tuple[float, float] | None = None,
                 visual_activity: Sequence[tuple[int, float, float]] | None = None) -> CropPath:
    """`turns` relatif awal Klip. `speaker_faces`: label pembicara → 0 (`face_a`) / 1 (`face_b`)."""
    path, _, _ = podcast_path_with_tracks(
        samples,
        turns,
        src_w,
        src_h,
        switch_hold_ms=switch_hold_ms,
        speaker_faces=speaker_faces,
        anchors=anchors,
        visual_activity=visual_activity,
    )
    return path


def auto_podcast_path(
    samples: Sequence[tuple[int, list[Face]]],
    multi_activity: Sequence[tuple[int, list[tuple[int, float, float]]]],
    turns: Sequence[Turn],
    src_w: int,
    src_h: int,
    *,
    switch_hold_ms: int = 1500,
    absent_switch_ms: int = 600,
) -> tuple[CropPath, list[int], str]:
    """Hitung jalur `podcast` otomatis (1, 2, atau 3+ pembicara) tanpa kotak manual."""
    crop_w, crop_h = crop_size(src_w, src_h)
    center_left = round(_left_for_center(0.5, src_w, crop_w))
    if not samples or not multi_activity:
        return CropPath(crop_w, crop_h, [(0, center_left)]), [0], "visual"

    if not any(entries for _, entries in multi_activity) and not any(fs for _, fs in samples):
        pts = [(t, center_left) for t, _ in samples]
        return CropPath(crop_w, crop_h, pts), [0] * len(samples), "visual"

    n_frames = len(multi_activity)
    dt_ms = (
        max(100, multi_activity[1][0] - multi_activity[0][0])
        if n_frames >= 2
        else round(1000 / SAMPLE_FPS)
    )
    win = max(3, round(1000 / dt_ms))
    if win % 2 == 0:
        win += 1

    slot_frames: dict[int, list[tuple[int, float, float]]] = {}
    max_faces_in_frame = 0
    for i, (_, entries) in enumerate(multi_activity):
        max_faces_in_frame = max(max_faces_in_frame, len(entries))
        for sid, cx, act in entries:
            slot_frames.setdefault(sid, []).append((i, cx, act))

    slot_locked_cx: dict[int, dict[int, float]] = {}
    smooth_act: dict[int, list[float]] = {}
    for sid, obs in slot_frames.items():
        locked_cxs = _deadzone_lock([cx for _, cx, _ in obs])
        slot_locked_cx[sid] = {idx: scx for (idx, _, _), scx in zip(obs, locked_cxs, strict=False)}
        raw = [0.0] * n_frames
        for idx, _, act in obs:
            raw[idx] = float(act)
        smooth_act[sid] = _mean_smooth(raw, win)

    max_smooth_act = max((max(vals) for vals in smooth_act.values()), default=0.0)
    if max_faces_in_frame >= 2 and max_smooth_act < VISUAL_NOISE_FLOOR:
        return podcast_path_with_tracks(
            samples,
            turns,
            src_w,
            src_h,
            switch_hold_ms=switch_hold_ms,
        )

    last_cx = 0.5
    current_slot: int | None = None
    switched_at = multi_activity[0][0]
    absent_since: int | None = None
    points: list[tuple[int, int]] = []
    chosen: list[int] = []

    for i, (t_ms, entries) in enumerate(multi_activity):
        if not entries:
            if current_slot is not None and absent_since is None:
                absent_since = t_ms
            points.append((t_ms, round(_left_for_center(last_cx, src_w, crop_w))))
            chosen.append(0 if current_slot is None else current_slot)
            continue

        visible_map = {sid: (cx, smooth_act[sid][i]) for sid, cx, _ in entries}
        best_sid = max((sid for sid, _, _ in entries), key=lambda s: visible_map[s][1])
        best_act = visible_map[best_sid][1]

        if current_slot is None:
            current_slot = best_sid
            switched_at = t_ms
            absent_since = None
        elif current_slot not in visible_map:
            if absent_since is None:
                absent_since = t_ms
            if t_ms - absent_since >= absent_switch_ms:
                current_slot = best_sid
                switched_at = t_ms
                absent_since = None
        else:
            absent_since = None
            if len(entries) >= 2 and t_ms - switched_at >= switch_hold_ms:
                cur_act = visible_map[current_slot][1]
                if (
                    best_sid != current_slot
                    and best_act >= VISUAL_NOISE_FLOOR
                    and best_act > cur_act * VISUAL_SWITCH_RATIO + VISUAL_SWITCH_MARGIN
                ):
                    current_slot = best_sid
                    switched_at = t_ms

        if current_slot in visible_map:
            last_cx = slot_locked_cx[current_slot].get(i, visible_map[current_slot][0])
        points.append((t_ms, round(_left_for_center(last_cx, src_w, crop_w))))
        chosen.append(current_slot)

    return CropPath(crop_w, crop_h, points), chosen, "visual"


def cuts(path: CropPath, min_jump_px: int) -> list[int]:
    """Waktu (ms) ketika jendela crop melompat ≥ `min_jump_px` (perpindahan wajah)."""
    return [t1 for (_, x0), (t1, x1) in zip(path.points, path.points[1:], strict=False)
            if abs(x1 - x0) >= min_jump_px]


def sendcmd_text(path: CropPath, duration_ms: int, fps: int = OUTPUT_FPS,
                 hard_cuts: bool = False) -> str:
    """Satu perintah `crop x` per frame keluaran. `hard_cuts`: tanpa interpolasi (podcast)."""
    lines = []
    frames = max(1, round(duration_ms * fps / 1000))
    j = 0
    for n in range(frames):
        t = n * 1000 / fps
        if hard_cuts:
            while j + 1 < len(path.points) and path.points[j + 1][0] <= t:
                j += 1
            x = path.points[j][1]
        else:
            x = path.x_at(t)
        lines.append(f"{t / 1000:.4f} crop x {round(x / 2) * 2};")
    return "\n".join(lines) + "\n"


def _escape_filter_path(path: Path) -> str:
    return str(path).replace("\\", "/").replace(":", "\\:").replace("'", "\\'")


def filter_for_path(path: CropPath, cmd_file: Path, out_w: int = 1080, out_h: int = 1920) -> str:
    """Filtergraph `[0:v] → [vout]` untuk jalur crop (file perintah dari `sendcmd_text`)."""
    x0 = round(path.points[0][1] / 2) * 2
    return (f"[0:v]sendcmd=f='{_escape_filter_path(cmd_file)}',"
            f"crop={path.crop_w}:{path.crop_h}:{x0},"  # y default: tengah
            f"scale={out_w}:{out_h}:flags=lanczos,setsar=1[vout]")
