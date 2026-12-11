"""Kalibrasi saran Preset Layout T-062 (keputusan #86): kestabilan = proporsi dekat median."""

import random

from klipin.layout.face_detect import Face
from klipin.layout.regions import suggest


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
