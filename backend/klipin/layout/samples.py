"""Baca sampel frame video untuk analisis layout (seek OpenCV, diperkecil ke lebar 960 px)."""

import cv2
import numpy as np

FRAME_WIDTH = 960
EDGE_FRAMES = 30


def read_frame(cap: cv2.VideoCapture, t_ms: int) -> np.ndarray | None:
    cap.set(cv2.CAP_PROP_POS_MSEC, t_ms)
    ok, frame = cap.read()
    if not ok or frame is None:
        return None
    h, w = frame.shape[:2]
    if w > FRAME_WIDTH:
        frame = cv2.resize(frame, (FRAME_WIDTH, round(h * FRAME_WIDTH / w)),
                           interpolation=cv2.INTER_AREA)
    return frame


def gray_frames(cap: cv2.VideoCapture, times: list[int]) -> list[np.ndarray]:
    stride = max(1, len(times) // EDGE_FRAMES)
    frames = (read_frame(cap, t) for t in times[::stride][:EDGE_FRAMES])
    return [cv2.cvtColor(f, cv2.COLOR_BGR2GRAY) for f in frames if f is not None]
