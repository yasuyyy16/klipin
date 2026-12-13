"""Argumen FFmpeg untuk segmen adegan video faceless: satu gambar atau video, tanpa audio (K-99).

Semua segmen memakai parameter encode dan metadata warna yang sama, supaya bisa digabung
dengan `-c copy`.
"""

from pathlib import Path

WIDTH, HEIGHT, FPS = 1080, 1920, 30
ZOOM = 0.08  # gambar diam membesar 8% sepanjang adegan supaya tidak kaku
_ENCODE = ["-an", "-c:v", "libx264", "-preset", "veryfast", "-r", str(FPS), "-pix_fmt", "yuv420p",
           "-video_track_timescale", "15360"]


def _cover(width: int, height: int) -> str:
    return (f"scale={width}:{height}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={width}:{height}")


def _finish(ass_filter: str) -> str:
    return ("scale=out_color_matrix=bt709:out_range=tv,format=yuv420p,setsar=1,"
            "setparams=range=tv:color_primaries=bt709:color_trc=bt709:colorspace=bt709,"
            f"{ass_filter}[v]")


def _output(frames: int, out: Path) -> list[str]:
    return ["-map", "[v]", "-frames:v", str(frames), *_ENCODE, str(out)]


def image_args(src: Path, frames: int, ass_filter: str, out: Path) -> list[str]:
    """Gambar diam dengan zoom pelan. Bagian transparan jadi hitam.

    Gambar diperbesar 2x sebelum `zoompan`, karena zoompan menggeser per piksel utuh dan
    tampak bergetar bila langsung di ukuran akhir."""
    graph = (f"[0:v]format=rgba,{_cover(WIDTH * 2, HEIGHT * 2)},split[a][b];"
             "[a]drawbox=color=black:t=fill:replace=1[bg];[bg][b]overlay=format=auto,format=gbrp,"
             f"zoompan=z='1+{ZOOM}*on/{frames}':x='(iw-iw/zoom)/2':y='(ih-ih/zoom)/2'"
             f":d={frames}:s={WIDTH}x{HEIGHT}:fps={FPS},{_finish(ass_filter)}")
    return ["-i", str(src), "-filter_complex", graph, *_output(frames, out)]


def video_args(src: Path, frames: int, ass_filter: str, out: Path) -> list[str]:
    """Video tanpa suara: diulang bila lebih pendek dari adegan, dipotong bila lebih panjang."""
    graph = f"[0:v]fps={FPS},{_cover(WIDTH, HEIGHT)},{_finish(ass_filter)}"
    return ["-stream_loop", "-1", "-i", str(src), "-filter_complex", graph, *_output(frames, out)]


def animation_args(src: Path, frames: int, ass_filter: str, out: Path) -> list[str]:
    """Animasi buatan LLM: frame terakhir ditahan bila narasinya lebih panjang (K-100)."""
    graph = f"[0:v]fps={FPS},tpad=stop_mode=clone:stop=-1,{_finish(ass_filter)}"
    return ["-i", str(src), "-filter_complex", graph, *_output(frames, out)]


SEGMENT_ARGS = {"image": image_args, "video": video_args, "animation": animation_args}


def join_args(parts_list: Path, voice: Path, out: Path) -> list[str]:
    return ["-f", "concat", "-safe", "0", "-i", str(parts_list), "-i", str(voice),
            "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-ac", "2",
            "-shortest", "-movflags", "+faststart", str(out)]
