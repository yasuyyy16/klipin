"""Kalibrasi saran Preset Layout T-062 (keputusan #86): kestabilan = proporsi dekat median."""

import random

import numpy as np

from klipin.layout.face_detect import Face
from klipin.layout.regions import Region, cam_panel, content_beside, local_cam, suggest
from klipin.media.ffmpeg import cover_crop


def face(cx, cy, size=0.1):
    return Face(cx - size / 2, cy - size / 2, size, size, 0.9)


def test_gaming_survives_stray_game_faces():
    rng = random.Random(1)
    samples = [[face(0.9, 0.7)] for _ in range(80)]
    # 20% sampel: wajah karakter game yang lebih besar di tengah layar
    samples += [[face(0.9, 0.7), face(rng.uniform(0.2, 0.6), rng.uniform(0.2, 0.6), 0.2)]
                for _ in range(20)]
    found = suggest(samples)
    assert found.preset == "gaming"
    assert found.regions[0].x > 0.7  # cam tetap di kanan bawah, bukan di wajah nyasar


def test_gaming_with_frequent_cutscene_faces_larger_than_facecam():
    # Putaran 2 T-062 (keputusan #88): cutscene GTA di 40% sampel, wajah karakter lebih besar
    # dari facecam. Wajah utama = posisi yang paling sering muncul, bukan wajah terbesar.
    rng = random.Random(4)
    samples = [[face(0.9, 0.67)] for _ in range(60)]
    samples += [[face(0.9, 0.67), face(rng.uniform(0.2, 0.6), rng.uniform(0.2, 0.5), 0.15)]
                for _ in range(40)]
    found = suggest(samples)
    assert found.preset == "gaming"
    assert found.regions[0].x > 0.7


def test_crowded_irl_is_not_podcast():
    rng = random.Random(2)
    samples = [[face(rng.uniform(0.1, 0.9), rng.uniform(0.1, 0.6)),
                face(rng.uniform(0.1, 0.9), rng.uniform(0.1, 0.6))] for _ in range(100)]
    assert suggest(samples).preset == "irl"


def test_podcast_with_camera_cuts_moving_faces_vertically():
    rng = random.Random(3)
    samples = [[face(0.3, rng.uniform(0.2, 0.5), 0.15), face(0.7, rng.uniform(0.2, 0.5), 0.15)]
               for _ in range(100)]
    found = suggest(samples)
    assert found.preset == "podcast"
    assert [r.role for r in found.regions] == ["face_a", "face_b"]


def test_portrait_source_with_fixed_face_is_not_gaming():
    samples = [[face(0.55, 0.16)] for _ in range(50)]
    assert suggest(samples).preset == "gaming"
    assert suggest(samples, portrait=True).preset == "irl"


def test_gaming_when_facecam_moves_halfway():
    # Keputusan #102: facecam pindah tempat di tengah stream, tetapi diam di tiap bagiannya.
    samples = [[face(0.9, 0.3)] for _ in range(60)] + [[face(0.1, 0.85)] for _ in range(60)]
    assert suggest(samples).preset == "gaming"


def test_cam_without_panel_edges_keeps_whole_head_in_gaming_panel():
    # Chroma key tidak punya bingkai: region harus serasio panel cam (1080×672) agar `cover_crop`
    # tidak memotong dahi dan dagu.
    found = suggest([[Face(0.85, 0.78, 0.07, 0.16, 0.9)] for _ in range(20)])
    cam, content = found.regions
    assert abs((cam.w * 1920) / (cam.h * 1080) - 1080 / 672) < 0.02
    assert cam.x <= 0.85 and cam.x + cam.w >= 0.92
    assert cam.y < 0.78 and cam.y + cam.h >= 0.94
    crop = cover_crop((cam.x, cam.y, cam.w, cam.h), 1920, 1080, 1080, 672)
    assert crop.h >= 1.5 * 0.16 * 1080
    assert content.x + content.w <= cam.x + 1e-6


def test_content_stays_near_frame_center():
    # Aksi game ada di tengah layar: area konten tidak ditarik ke sisi yang jauh dari cam.
    for cam in (Region("cam", 0.8, 0.6, 0.2, 0.4, None), Region("cam", 0.0, 0.6, 0.2, 0.4, None)):
        c = content_beside(cam)
        assert abs(c.x + c.w / 2 - 0.5) < 0.01
    wide = content_beside(Region("cam", 0.7, 0.6, 0.3, 0.4, None))
    assert (wide.x, wide.w) == (0.2, 0.5)


def test_local_cam_follows_moved_facecam():
    old = Region("cam", 0.8, 0.1, 0.2, 0.3, None)
    moved = local_cam([[face(0.9, 0.85, 0.08)] for _ in range(8)], old)
    assert [r.role for r in moved] == ["cam", "content"] and moved[0].y > 0.5
    # masih di dalam region stream, terlalu sedikit sampel, atau tidak stabil: tetap region stream
    assert local_cam([[face(0.9, 0.25, 0.08)] for _ in range(8)], old) is None
    assert local_cam([[face(0.9, 0.85, 0.08)]] * 2, old) is None
    rng = random.Random(5)
    assert local_cam([[face(rng.random(), rng.random())] for _ in range(20)], old) is None


def test_head_outline_is_not_taken_for_a_cam_panel():
    # Chroma key: tepi kepala yang diam membentuk "bingkai" yang kuat, tetapi hanya sebesar wajah.
    frame = np.full((540, 960), 40, np.uint8)
    frame[410:520, 810:890] = 220
    cam = cam_panel([frame] * 5, (0.85, 0.78, 0.92, 0.94), 1.0)
    assert cam.w > 0.2 and cam.h > 0.3


def test_local_cam_ignores_still_game_art():
    # Klip #86: poster di menu PS5 lebih diam daripada streamer, tetapi facecam tidak pindah.
    rng = random.Random(6)
    old = Region("cam", 0.7, 0.65, 0.3, 0.35, None)
    samples = [[face(0.56, 0.42, 0.1), face(rng.uniform(0.84, 0.92), rng.uniform(0.78, 0.86), 0.07)]
               for _ in range(12)]
    assert local_cam(samples, old) is None
