"""Pendeteksi MediaPipe ditutup bersama pembungkusnya, bukan menunggu Python berhenti."""

import gc

from klipin.layout.face_detect import MediaPipeDetector


def test_mediapipe_handle_is_released_with_its_wrapper():
    detector = MediaPipeDetector()
    raw = detector._det
    assert raw._handle
    del detector
    gc.collect()
    assert raw._handle is None
