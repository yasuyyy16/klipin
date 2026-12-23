"""T-033: jalur crop dinamis `irl` & `podcast` (wajah asli 5 fps + FFmpeg sendcmd). TC-019."""

import itertools
import subprocess
from pathlib import Path

import cv2
import numpy as np
import pytest

from klipin.layout import crop_path as cp
from klipin.layout.face_detect import Face, FaceDetector
from klipin.media import probe

FIXTURES = Path(__file__).resolve().parents[1] / "fixtures"
IRL = FIXTURES / "irl_moving_face_30s.mp4"
PODCAST = FIXTURES / "podcast_two_faces_30s.mp4"
SRC_W, SRC_H = 960, 540


@pytest.fixture(scope="module")
def detector():
    return FaceDetector()


@pytest.fixture(scope="module")
def irl_samples(detector):
    return cp.sample_faces(IRL, 0, 30_000, detector.detect)


@pytest.fixture(scope="module")
def podcast_samples(detector):
    return cp.sample_faces(PODCAST, 0, 10_000, detector.detect)


def test_sampling_is_5_fps_over_clip(irl_samples):
    times = [t for t, _ in irl_samples]
    assert times[:3] == [0, 200, 400]
    assert 145 <= len(times) <= 151
    assert sum(bool(f) for _, f in irl_samples) >= 0.9 * len(irl_samples)


def test_irl_follows_face_without_shaking(irl_samples):
    path = cp.irl_path(irl_samples, SRC_W, SRC_H, max_pan_pct_per_s=5)
    assert (path.crop_w, path.crop_h) == (304, 540)
    xs = dict(path.points)
    per_second = [xs[t] for t in range(0, 30_001, 1000) if t in xs]
    assert len(per_second) >= 29
    jumps = [abs(b - a) for a, b in itertools.pairwise(per_second)]
    assert max(jumps) <= 0.05 * SRC_W + 1  # simpangan antar-detik ≤ 5% lebar
    assert all(0 <= x <= SRC_W - path.crop_w for _, x in path.points)
    # tetap mengikuti wajah: pusat crop rata-rata dekat pusat wajah
    errors = [abs(xs[t] + path.crop_w / 2 - max(f, key=lambda f: f.area).cx * SRC_W)
              for t, f in irl_samples if f]
    assert sum(errors) / len(errors) < 0.1 * SRC_W


def test_tc019_podcast_switch_at_most_once_per_1_5_s(podcast_samples):
    turns = [cp.Turn(t, t + 500, "S1" if (t // 500) % 2 == 0 else "S2")
             for t in range(0, 10_000, 500)]
    path = cp.podcast_path(podcast_samples, turns, SRC_W, SRC_H, switch_hold_ms=1500)
    switches = cp.cuts(path, min_jump_px=path.crop_w // 2)
    assert switches, "crop harus tetap berpindah ke pembicara lain"
    gaps = [b - a for a, b in zip([0, *switches], switches, strict=False)]
    assert min(gaps) >= 1500


def test_podcast_follows_active_speaker(podcast_samples):
    # Fixture: kiri terdengar 0–5 dtk, kanan 5–10 dtk
    turns = [cp.Turn(0, 5000, "S1"), cp.Turn(5000, 10_000, "S2")]
    path = cp.podcast_path(podcast_samples, turns, SRC_W, SRC_H)
    center = {t: x + path.crop_w / 2 for t, x in path.points}
    assert all(center[t] < SRC_W / 2 for t in center if t < 5000)
    assert all(center[t] > SRC_W / 2 for t in center if t >= 5000)
    assert cp.cuts(path, path.crop_w // 2) == [5000]
    # pemetaan eksplisit membalik sisi
    flipped = cp.podcast_path(podcast_samples, turns, SRC_W, SRC_H,
                              speaker_faces={"S1": 1, "S2": 0})
    assert flipped.points[0][1] + flipped.crop_w / 2 > SRC_W / 2


def test_sendcmd_render_matches_path(irl_samples, tmp_path):
    path = cp.irl_path(irl_samples, SRC_W, SRC_H)
    cmd = tmp_path / "crop cmds.txt"  # spasi & huruf drive: uji escaping path di filter
    cmd.write_text(cp.sendcmd_text(path, 3000), encoding="utf-8")
    out = tmp_path / "irl.mp4"
    subprocess.run([probe.ffmpeg_bin(), "-loglevel", "error", "-y", "-t", "3", "-i", str(IRL),
                    "-filter_complex", cp.filter_for_path(path, cmd), "-map", "[vout]",
                    "-c:v", "libx264", "-preset", "veryfast", "-r", "30", "-pix_fmt", "yuv420p",
                    str(out)], check=True)
    cap = cv2.VideoCapture(str(out))
    assert (cap.get(cv2.CAP_PROP_FRAME_WIDTH), cap.get(cv2.CAP_PROP_FRAME_HEIGHT)) == (1080, 1920)
    cap.set(cv2.CAP_PROP_POS_MSEC, 2000)
    ok, frame = cap.read()
    assert ok
    src = cv2.VideoCapture(str(IRL))
    src.set(cv2.CAP_PROP_POS_MSEC, 2000)
    _, sframe = src.read()
    x = round(path.x_at(2000) / 2) * 2
    exp = cv2.resize(sframe[:, x:x + path.crop_w], (1080, 1920), interpolation=cv2.INTER_LANCZOS4)
    small = [cv2.resize(f, (270, 480), interpolation=cv2.INTER_AREA) for f in (frame, exp)]
    assert cv2.PSNR(*small) >= 25
    wrong = cv2.resize(sframe[:, :path.crop_w], (1080, 1920))
    assert cv2.PSNR(small[0], cv2.resize(wrong, (270, 480), interpolation=cv2.INTER_AREA)) < 20


def test_sendcmd_text_interpolates_and_cuts_between_frames():
    path = cp.CropPath(304, 540, [(0, 0), (1000, 100)])
    smooth = cp.sendcmd_text(path, 1000, fps=10).splitlines()
    assert smooth[0] == "0.0000 crop x 0;" and smooth[5] == "0.5000 crop x 50;"
    # dua titik berjarak 1 ms = potongan; perintahnya tepat di waktu itu, bukan di frame berikutnya
    cut = cp.CropPath(304, 540, [(0, 0), (449, 0), (450, 100), (1000, 100)])
    lines = cp.sendcmd_text(cut, 1000, fps=10).splitlines()
    assert "0.4000 crop x 0;" in lines and "0.4500 crop x 100;" in lines
    assert not any(ln.endswith(" 50;") for ln in lines)


def test_crop_size_and_no_faces():
    assert cp.crop_size(1920, 1080) == (608, 1080)
    assert cp.crop_size(1080, 1920) == (1080, 1920)
    empty = [(t, []) for t in range(0, 2000, 200)]
    path = cp.irl_path(empty, SRC_W, SRC_H)
    assert {x for _, x in path.points} == {328}  # tengah
    assert cp.irl_path([], SRC_W, SRC_H).points == [(0, 328)]


def test_single_face_sample_keeps_tracks():
    left, right = Face(0.2, 0.3, 0.1, 0.2, 0.9), Face(0.7, 0.3, 0.1, 0.2, 0.9)
    samples = [(0, [left, right]), (200, [right]), (400, [left, right])]
    path = cp.podcast_path(samples, [cp.Turn(0, 1000, "S2")], SRC_W, SRC_H,
                           speaker_faces={"S2": 1})
    assert all(x + path.crop_w / 2 > SRC_W / 2 for _, x in path.points)


def test_podcast_respects_swapped_anchors(podcast_samples):
    turns = [cp.Turn(0, 5000, "S1"), cp.Turn(5000, 10_000, "S2")]
    path = cp.podcast_path(podcast_samples, turns, SRC_W, SRC_H, anchors=(0.75, 0.25))
    center = {t: x + path.crop_w / 2 for t, x in path.points}
    assert all(center[t] > SRC_W / 2 for t in center if t < 5000)
    assert all(center[t] < SRC_W / 2 for t in center if t >= 5000)


def test_face_detector_falls_back_when_primary_finds_fewer_than_two():
    class Stub:
        def __init__(self, out):
            self.out = out

        def detect(self, frame):
            return self.out

    det = FaceDetector.__new__(FaceDetector)
    f1 = Face(0.2, 0.3, 0.1, 0.2, 0.9)
    f2 = Face(0.7, 0.3, 0.1, 0.2, 0.9)
    frame = np.zeros((10, 10, 3), dtype=np.uint8)

    det.primary = Stub([f1])
    det.fallback = Stub([f1, f2])
    assert len(det.detect(frame)) == 2

    det.primary = Stub([f1])
    det.fallback = Stub([])
    assert det.detect(frame) == [f1]


def _drawn_face(dx: int, mouth_h: int, grin: bool = False):
    """Wajah gambar: mata, hidung, dan mulut yang terbuka setinggi `mouth_h` piksel."""
    rng = np.random.default_rng(1)
    frame = rng.integers(60, 80, (540, 960), dtype=np.uint8)
    x, y = 400 + dx, 200
    cv2.ellipse(frame, (x + 60, y + 75), (60, 75), 0, 0, 360, 170, -1)
    for eye in (35, 85):
        cv2.circle(frame, (x + eye, y + 55), 9, 30, -1)
    cv2.ellipse(frame, (x + 60, y + 115), (28, max(1, mouth_h)), 0, 0, 360, 250 if grin else 40, -1)
    return frame, Face(x / 960, y / 540, 120 / 960, 150 / 540, 0.9)


def test_tc113_talking_scores_higher_than_a_moving_grin():
    def score(frames):
        patches = [cp._talk_patches(*f) for f in frames]
        return sum(cp._talk_score(a, b) for a, b in itertools.pairwise(patches)) / (len(frames) - 1)

    talking = score([_drawn_face(0, h) for h in (2, 14, 4, 16, 3, 12)])
    grin_and_nod = score([_drawn_face(dx, 14, grin=True) for dx in (0, 6, -4, 5, -6, 3)])
    assert talking > cp.VISUAL_NOISE_FLOOR > grin_and_nod


def test_auto_podcast_focuses_single_person_when_other_chair_empty():
    right = Face(0.7, 0.25, 0.14, 0.28, 0.95)
    times = list(range(0, 6_000, 200))
    samples = [(t, [right]) for t in times]
    multi_activity = [(t, [(0, right.cx, 10.0)]) for t in times]
    path, chosen, source = cp.auto_podcast_path(
        samples,
        multi_activity,
        [],
        SRC_W,
        SRC_H,
        switch_hold_ms=1500,
    )
    assert source == "visual"
    assert chosen == [0] * len(times)
    assert all(x + path.crop_w / 2 > SRC_W / 2 for _, x in path.points)


def test_auto_podcast_tracks_three_speakers_by_mouth_motion():
    f_left = Face(0.12, 0.25, 0.12, 0.24, 0.95)
    f_mid = Face(0.45, 0.25, 0.12, 0.24, 0.95)
    f_right = Face(0.78, 0.25, 0.12, 0.24, 0.95)
    times = list(range(0, 12_000, 200))
    samples = [(t, [f_left, f_mid, f_right]) for t in times]
    multi_activity = []
    for t in times:
        if t < 4000:
            entries = [(0, f_left.cx, 15.0), (1, f_mid.cx, 1.0), (2, f_right.cx, 1.0)]
        elif t < 8000:
            entries = [(0, f_left.cx, 1.0), (1, f_mid.cx, 16.0), (2, f_right.cx, 1.0)]
        else:
            entries = [(0, f_left.cx, 1.0), (1, f_mid.cx, 1.0), (2, f_right.cx, 17.0)]
        multi_activity.append((t, entries))

    path, chosen, source = cp.auto_podcast_path(
        samples,
        multi_activity,
        [],
        SRC_W,
        SRC_H,
        switch_hold_ms=1500,
    )
    assert source == "visual"
    by_t = {t: (x + path.crop_w / 2, tr) for (t, x), tr in zip(path.points, chosen, strict=False)}
    assert by_t[0][1] == 0 and by_t[0][0] < SRC_W * 0.35
    assert by_t[5000][1] == 1 and SRC_W * 0.35 <= by_t[5000][0] <= SRC_W * 0.65
    assert by_t[10_000][1] == 2 and by_t[10_000][0] > SRC_W * 0.65


def test_auto_podcast_locks_camera_steady_during_small_head_motion():
    times = list(range(0, 6_000, 200))
    samples = []
    multi_activity = []
    for idx, t in enumerate(times):
        cx = 0.22 + (0.03 if idx % 2 == 0 else -0.03)
        samples.append((t, [Face(cx - 0.06, 0.25, 0.12, 0.24, 0.95)]))
        multi_activity.append((t, [(0, cx, 12.0)]))
    path, chosen, source = cp.auto_podcast_path(samples, multi_activity, [], SRC_W, SRC_H)
    assert source == "visual"
    assert chosen == [0] * len(times)
    assert len({x for _, x in path.points}) == 1


def _auto(rows, **kw):
    """`rows`: (t_ms, [(slot, cx, gerak mulut)])."""
    samples = [(t, [Face(cx - 0.05, 0.2, 0.1, 0.2, 0.9) for _, cx, _ in entries]) for t, entries in rows]
    path, _, _ = cp.auto_podcast_path(samples, rows, [], SRC_W, SRC_H, **kw)
    return path, lambda t: (path.x_at(t) + path.crop_w / 2) / SRC_W


def test_tc113_new_camera_angle_is_framed_from_its_first_frame():
    # Kamera sumber berganti di 2050 ms; sampel wajah berikutnya baru di 2200 ms.
    rows = [(t, [(0, 0.3, 9.0)] if t < 2050 else [(1, 0.6, 9.0)]) for t in range(0, 4000, 200)]
    path, center = _auto(rows, shot_cuts=[2050])
    assert center(2049) == pytest.approx(0.3, abs=0.01)
    assert center(2050) == pytest.approx(0.6, abs=0.01)
    assert cp.cuts(path, 20) == [2050]


def test_same_slot_in_new_camera_angle_still_cuts():
    rows = [(t, [(0, 0.40 if t < 2050 else 0.52, 9.0)]) for t in range(0, 4000, 200)]
    _, center = _auto(rows, shot_cuts=[2050])
    assert center(2049) == pytest.approx(0.40, abs=0.01)
    assert center(2050) == pytest.approx(0.52, abs=0.01)


def test_moving_person_is_panned_not_jumped():
    # Bergeser 25% lebar frame dalam 2 detik.
    rows = [(t, [(0, 0.3 + 0.25 * min(1, max(0, (t - 3000) / 2000)), 9.0)]) for t in range(0, 9000, 200)]
    path, center = _auto(rows)
    per_frame = [abs(center(t + 33) - center(t)) for t in range(0, 8800, 33)]
    assert max(per_frame) < 0.01
    assert cp.cuts(path, round(0.06 * SRC_W)) == []
    assert center(1000) == pytest.approx(0.3, abs=0.02) and center(8000) == pytest.approx(0.55, abs=0.06)
    assert all(abs(center(t) - e[0][1]) < 0.11 for t, e in rows)  # wajah tidak keluar dari crop


def test_speaker_change_is_a_cut_at_most_once_per_hold():
    rows = [(t, [(0, 0.25, 12.0 if t < 3000 else 1.0), (1, 0.75, 1.0 if t < 3000 else 12.0)])
            for t in range(0, 7000, 200)]
    path, center = _auto(rows)
    [at] = cp.cuts(path, 20)
    assert 2400 <= at <= 3200
    assert center(at - 1) == pytest.approx(0.25, abs=0.01) and center(at) == pytest.approx(0.75, abs=0.01)


def test_short_reaction_does_not_steal_the_camera():
    rows = [(t, [(0, 0.25, 10.0), (1, 0.75, 14.0 if 3000 <= t < 3400 else 1.0)]) for t in range(0, 7000, 200)]
    path, _ = _auto(rows)
    assert cp.cuts(path, 20) == []


def test_no_speaker_change_right_before_the_source_cuts():
    # Pembicara berganti 600 ms sebelum kamera sumber berpindah: cukup satu potongan.
    rows = [(t, [(0, 0.25, 10.0 if t < 3400 else 1.0), (1, 0.75, 1.0 if t < 3400 else 10.0)] if t < 4000
             else [(2, 0.5, 10.0)]) for t in range(0, 7000, 200)]
    path, _ = _auto(rows, shot_cuts=[3990])
    assert cp.cuts(path, 20) == [3990]


def test_person_who_leaves_is_replaced_at_once_but_a_missed_detection_is_not():
    gone = [(t, [(0, 0.25, 9.0)] if t < 2000 else [(1, 0.75, 9.0)]) for t in range(0, 4000, 200)]
    path, _ = _auto(gone)
    assert cp.cuts(path, 20) == [2000]
    blink = [(t, [(1, 0.75, 1.0)] + ([] if t in (2000, 2200) else [(0, 0.25, 9.0)])) for t in range(0, 4000, 200)]
    path, _ = _auto(blink)
    assert cp.cuts(path, 20) == []


def test_angle_without_faces_is_centered():
    rows = [(t, [(0, 0.2, 9.0)] if t < 2000 else []) for t in range(0, 4000, 200)]
    _, center = _auto(rows, shot_cuts=[1995])
    assert center(1994) == pytest.approx(0.2, abs=0.01) and center(3000) == pytest.approx(0.5, abs=0.01)


@pytest.fixture(scope="module")
def two_angles(tmp_path_factory):
    """Dua sudut kamera, 1 detik per sudut: hijau hanya di kiri, lalu hanya di kanan."""
    out = tmp_path_factory.mktemp("sudut") / "dua sudut.mp4"
    box = "drawbox=x={x}:y=0:w=320:h=540:color=green:t=fill"
    subprocess.run([probe.ffmpeg_bin(), "-loglevel", "error", "-y",
                    "-f", "lavfi", "-i", f"color=black:s={SRC_W}x{SRC_H}:r=30:d=1,{box.format(x=0)}",
                    "-f", "lavfi", "-i", f"color=white:s={SRC_W}x{SRC_H}:r=30:d=1,{box.format(x=640)}",
                    "-filter_complex", "[0:v][1:v]concat=n=2:v=1[v]", "-map", "[v]", "-c:v", "libx264",
                    "-pix_fmt", "yuv420p", str(out)], check=True)
    return out


def test_shot_cuts_are_relative_to_the_clip(two_angles):
    [at] = cp.shot_cuts(two_angles, 0, 2000)
    assert 967 < at <= 1000  # setelah frame terakhir sudut lama, sebelum frame pertama sudut baru
    [at] = cp.shot_cuts(two_angles, 417, 2000)
    assert 967 - 417 < at <= 1000 - 417
    assert cp.shot_cuts(two_angles, 0, 900) == []


@pytest.mark.parametrize("start_ms", [0, 417])
def test_render_has_no_wrong_frame_around_the_cut(two_angles, tmp_path, start_ms):
    duration = 2000 - start_ms
    left, right = 160 / SRC_W, 800 / SRC_W
    [at] = shots = cp.shot_cuts(two_angles, start_ms, 2000)
    path, _ = _auto([(t, [(0, left if t < at else right, 9.0)]) for t in range(0, duration, 200)], shot_cuts=shots)
    cmd = tmp_path / "cmd.txt"
    cmd.write_text(cp.sendcmd_text(path, duration), encoding="utf-8")
    out = tmp_path / "hasil.mp4"
    subprocess.run([probe.ffmpeg_bin(), "-loglevel", "error", "-y", "-ss", f"{start_ms / 1000:.3f}",
                    "-i", str(two_angles), "-filter_complex", cp.filter_for_path(path, cmd, 270, 480),
                    "-map", "[vout]", "-c:v", "libx264", "-r", "30", "-pix_fmt", "yuv420p", str(out)], check=True)
    cap, frames = cv2.VideoCapture(str(out)), 0
    while (ok_frame := cap.read())[0]:
        b, g, r = ok_frame[1][100:380, 20:250].reshape(-1, 3).mean(axis=0)
        assert g > 100 and b < 40 and r < 40, f"frame {frames}: {b:.0f},{g:.0f},{r:.0f}"
        frames += 1
    assert frames >= duration * 30 // 1000 - 1
