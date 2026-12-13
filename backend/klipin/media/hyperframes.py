"""HyperFrames (CLI Node + Chrome headless) untuk memeriksa dan merender adegan animasi (K-100)."""

import json
import os
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path
from typing import Any

import cv2

from klipin import animation
from klipin.config import ROOT_DIR, get_config
from klipin.media.probe import ffmpeg_bin
from klipin.media.scenes import FPS, HEIGHT, WIDTH
from klipin.worker.process import run_cancellable

CLI = ROOT_DIR / "frontend" / "node_modules" / "hyperframes" / "bin" / "hyperframes.mjs"
CHECK_TIMEOUT_S = 90
RENDER_TIMEOUT_S = 180
BROWSER_TIMEOUT_S = 900  # unduhan Chrome headless saat pertama dipakai
MSG_MISSING = ("Mesin animasi belum terpasang. Jalankan `pnpm install` di folder `frontend`, lalu "
               "coba lagi. Gambar sendiri tetap bisa dipakai.")
# Temuan `check` yang membuat adegan rusak, dan yang cukup mengganggu untuk diperbaiki sekali.
FATAL = {"page_error", "sweep_static"}
WORTH_FIXING = {"content_overlap", "text_occluded", "clipped_text", "text_box_overflow",
                "canvas_overflow"}


class HyperframesError(Exception):
    """Adegan tidak bisa diperiksa atau dirender; pesannya teknis, untuk log."""


def _fake() -> bool:
    return get_config().klipin_providers == "fake"


def available() -> bool:
    return _fake() or bool(shutil.which("node") and CLI.is_file() and animation.GSAP.is_file())


def _run(folder: Path, args: list[str], cancel: threading.Event, timeout_s: float) -> str:
    """Jalankan CLI di folder adegan; keluarannya dikembalikan walau perintahnya gagal."""
    env = {**os.environ, "HYPERFRAMES_NO_TELEMETRY": "1", "DO_NOT_TRACK": "1", "CI": "1",
           "HYPERFRAMES_FFMPEG_PATH": ffmpeg_bin()}
    with tempfile.TemporaryFile() as out:
        try:
            run_cancellable([shutil.which("node") or "node", str(CLI), *args], cancel,
                            timeout_s=timeout_s, cwd=folder, env=env, stdin=subprocess.DEVNULL,
                            stdout=out, stderr=subprocess.DEVNULL if "--json" in args else out)
        except subprocess.TimeoutExpired as exc:
            raise HyperframesError(f"{args[0]} melewati {timeout_s:.0f} detik") from exc
        except OSError as exc:
            raise HyperframesError(f"node gagal dijalankan: {exc}") from exc
        out.seek(0)
        return out.read().decode("utf-8", errors="replace")


def ensure_browser(folder: Path, cancel: threading.Event) -> None:
    if not _fake():
        folder.mkdir(parents=True, exist_ok=True)
        _run(folder, ["browser", "ensure"], cancel, BROWSER_TIMEOUT_S)


def _findings(report: dict[str, Any]) -> list[dict[str, Any]]:
    return [f for part in report.values() if isinstance(part, dict)
            for f in part.get("findings") or [] if isinstance(f, dict)]


def check(folder: Path, cancel: threading.Event) -> tuple[list[str], list[str]]:
    """`(fatal, sebaiknya diperbaiki)` dari `hyperframes check`."""
    if _fake():
        rusak = "gagal-animasi" in (folder / "index.html").read_text(encoding="utf-8")
        return (["page_error: contoh galat"] if rusak else []), []
    raw = _run(folder, ["check", "--json"], cancel, CHECK_TIMEOUT_S)
    try:
        report = json.loads(raw[raw.index("{"):])
    except ValueError as exc:
        raise HyperframesError(f"laporan check tidak terbaca: {raw[-300:]}") from exc
    fatal, minor = [], []
    for f in _findings(report):
        text = f"{f.get('code')}: {f.get('message')} {f.get('selector') or ''}".strip()[:300]
        if f.get("code") in FATAL or "not found" in str(f.get("message")):
            fatal.append(text)
        elif f.get("code") in WORTH_FIXING:
            minor.append(text)
    return list(dict.fromkeys(fatal)), list(dict.fromkeys(minor))[:8]


def render(folder: Path, frames: int, out: Path, cancel: threading.Event) -> None:
    """Render adegan ke `out`; HyperframesError bila hasilnya tidak ada, salah ukuran, atau kosong."""
    out.unlink(missing_ok=True)
    if _fake():
        subprocess.run([ffmpeg_bin(), "-v", "error", "-y", "-f", "lavfi", "-i",
                        f"testsrc2=s={WIDTH}x{HEIGHT}:r={FPS}", "-frames:v", str(frames),
                        "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(out)],
                       check=True)
        return
    log = _run(folder, ["render", "--quality", "looks", "--no-best-effort", "-o", str(out)], cancel,
               RENDER_TIMEOUT_S)
    if not out.is_file():
        raise HyperframesError(f"render tidak menghasilkan video: {log[-600:]}")
    _verify(out, frames)


def _verify(video: Path, frames: int) -> None:
    cap = cv2.VideoCapture(str(video))
    try:
        size = (int(cap.get(cv2.CAP_PROP_FRAME_WIDTH)), int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT)))
        count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
        if size != (WIDTH, HEIGHT) or abs(count - frames) > 1:
            raise HyperframesError(f"ukuran video salah: {size}, {count} dari {frames} frame")
        flat = 0
        for at in (0.1, 0.5, 0.9):
            cap.set(cv2.CAP_PROP_POS_FRAMES, int(count * at))
            ok, image = cap.read()
            if not ok:
                raise HyperframesError("frame video tidak terbaca")
            flat += float(image.std()) < 3
        if flat == 3:
            raise HyperframesError("layar kosong sepanjang adegan")
    finally:
        cap.release()
