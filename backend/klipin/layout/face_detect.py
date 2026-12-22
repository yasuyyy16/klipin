"""Deteksi wajah lokal di CPU (FR-006, INT-09): MediaPipe BlazeFace, cadangan OpenCV DNN (YuNet).

Model dibundel di `layout/models/` (lihat README di sana). Per frame: MediaPipe dulu; bila
tidak menemukan wajah (mis. wajah kecil di facecam pada frame besar) atau MediaPipe tidak
tersedia, YuNet dijalankan pada resolusi frame penuh. Koordinat keluaran ternormalisasi 0–1.
"""

import weakref
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import cv2
import numpy as np
import structlog

log = structlog.get_logger(__name__)

MODELS = Path(__file__).resolve().parent / "models"
BLAZEFACE = MODELS / "blaze_face_short_range.tflite"
YUNET = MODELS / "face_detection_yunet_2023mar.onnx"
MIN_SCORE = 0.6


@dataclass(frozen=True)
class Face:
    x: float
    y: float
    w: float
    h: float
    score: float
    mouth_box: tuple[float, float, float, float] | None = None

    @property
    def cx(self) -> float:
        return self.x + self.w / 2

    @property
    def cy(self) -> float:
        return self.y + self.h / 2

    @property
    def area(self) -> float:
        return self.w * self.h


def _clip_face(
    x: float,
    y: float,
    w: float,
    h: float,
    fw: int,
    fh: int,
    score: float,
    mouth_box: tuple[float, float, float, float] | None = None,
) -> Face | None:
    x0, y0 = max(0.0, x / fw), max(0.0, y / fh)
    x1, y1 = min(1.0, (x + w) / fw), min(1.0, (y + h) / fh)
    if x1 - x0 <= 0 or y1 - y0 <= 0:
        return None
    return Face(x0, y0, x1 - x0, y1 - y0, float(score), mouth_box)


class Detector(Protocol):
    def detect(self, frame_bgr: np.ndarray) -> list[Face]: ...


class MediaPipeDetector:
    def __init__(self) -> None:
        import mediapipe as mp
        from mediapipe.tasks.python import BaseOptions, vision

        self._mp = mp
        self._det = vision.FaceDetector.create_from_options(vision.FaceDetectorOptions(
            base_options=BaseOptions(model_asset_path=str(BLAZEFACE)),
            min_detection_confidence=MIN_SCORE))
        # tanpa ini MediaPipe baru ditutup saat Python sudah setengah berhenti, lalu error
        weakref.finalize(self, self._det.close)

    def detect(self, frame_bgr: np.ndarray) -> list[Face]:
        h, w = frame_bgr.shape[:2]
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        result = self._det.detect(self._mp.Image(image_format=self._mp.ImageFormat.SRGB, data=rgb))
        faces = []
        for d in result.detections:
            b = d.bounding_box
            x0, y0 = max(0.0, b.origin_x / w), max(0.0, b.origin_y / h)
            x1, y1 = min(1.0, (b.origin_x + b.width) / w), min(1.0, (b.origin_y + b.height) / h)
            fw_n, fh_n = x1 - x0, y1 - y0
            mouth = None
            if fw_n > 0 and fh_n > 0:
                kps = getattr(d, "keypoints", None) or []
                if len(kps) >= 4 and hasattr(kps[3], "x") and hasattr(kps[3], "y"):
                    mx, my = float(kps[3].x), float(kps[3].y)
                    mw_n, mh_n = max(0.01, fw_n * 0.45), max(0.01, fh_n * 0.25)
                    mouth = (
                        max(0.0, mx - mw_n / 2),
                        max(0.0, my - mh_n / 2),
                        min(1.0, mx + mw_n / 2),
                        min(1.0, my + mh_n / 2),
                    )
                else:
                    mouth = (
                        x0 + 0.22 * fw_n,
                        y0 + 0.62 * fh_n,
                        x0 + 0.78 * fw_n,
                        y0 + 0.94 * fh_n,
                    )
            face = _clip_face(b.origin_x, b.origin_y, b.width, b.height, w, h,
                              d.categories[0].score if d.categories else 0.0, mouth)
            if face:
                faces.append(face)
        return faces


class YuNetDetector:
    def __init__(self) -> None:
        self._det = cv2.FaceDetectorYN.create(str(YUNET), "", (320, 320), MIN_SCORE)

    def detect(self, frame_bgr: np.ndarray) -> list[Face]:
        h, w = frame_bgr.shape[:2]
        self._det.setInputSize((w, h))
        _, found = self._det.detect(frame_bgr)
        faces = []
        for f in [] if found is None else found:
            fx, fy, fw_px, fh_px = float(f[0]), float(f[1]), float(f[2]), float(f[3])
            mx = (float(f[10]) + float(f[12])) / 2.0
            my = (float(f[11]) + float(f[13])) / 2.0
            mw = max(fw_px * 0.35, abs(float(f[12]) - float(f[10])) * 1.5)
            mh = max(fh_px * 0.22, mw * 0.8)
            mouth = (
                max(0.0, (mx - mw / 2.0) / w),
                max(0.0, (my - mh / 2.0) / h),
                min(1.0, (mx + mw / 2.0) / w),
                min(1.0, (my + mh / 2.0) / h),
            )
            face = _clip_face(fx, fy, fw_px, fh_px, w, h, float(f[14]), mouth)
            if face:
                faces.append(face)
        return faces


class FaceDetector:
    """MediaPipe → YuNet per frame. Gagal memuat MediaPipe → hanya YuNet."""

    def __init__(self) -> None:
        self.primary: Any = None
        try:
            self.primary = MediaPipeDetector()
        except Exception as e:  # noqa: BLE001 — paket/model MediaPipe rusak: pakai cadangan
            log.warning("MediaPipe tidak tersedia, memakai YuNet", error=str(e))
        self.fallback = YuNetDetector()

    @property
    def name(self) -> str:
        return "mediapipe+yunet" if self.primary else "yunet"

    def detect(self, frame_bgr: np.ndarray) -> list[Face]:
        faces = self.primary.detect(frame_bgr) if self.primary else []
        if len(faces) >= 2:
            return faces
        fallback = self.fallback.detect(frame_bgr)
        return fallback if len(fallback) > len(faces) else faces
