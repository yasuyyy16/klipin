"""Graf FFmpeg untuk lapisan edit Klip (FR-028): overlay gambar/video, audio, intro & outro.

Murni, tanpa I/O. Urutan: layout 9:16 → overlay (urut `sort_order`) → subtitle ASS (selalu di
atas overlay) → sambung intro & outro. Waktu lapisan relatif terhadap awal Klip.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

from klipin.cuts import TRANSITION_MS, speed_of, transition_of
from klipin.media.loudness import LIMITER

OUT_W, OUT_H, FPS, RATE = 1080, 1920, 30, 48_000
BUMPER_MAX_MS = 15_000
BUMPER_IMAGE_MS = 3_000
AUDIO_FORMAT = f"aresample={RATE},aformat=sample_fmts=fltp:channel_layouts=stereo"


@dataclass(frozen=True)
class Layer:
    path: Path
    kind: str  # image | audio | video
    role: str  # overlay | audio | intro | outro
    asset_duration_ms: int | None = None
    has_audio: bool = False
    start_ms: int = 0
    duration_ms: int | None = None  # None = sampai akhir Klip atau akhir file
    trim_start_ms: int = 0
    fit: str = "box"
    x_pct: float = 50.0
    y_pct: float = 50.0
    width_pct: float = 40.0
    volume_pct: int = 100
    loop: bool = False


@dataclass(frozen=True)
class Composite:
    input_args: list[str]  # input tambahan, ditulis setelah input video sumber (indeks 1, 2, …)
    filtergraph: str  # berakhir dengan [vout] dan [aout]
    intro_ms: int
    total_ms: int


def _s(ms: int) -> str:
    return f"{ms / 1000:.3f}"


def _even(value: float) -> int:
    return max(2, int(value) // 2 * 2)


def bumper_duration_ms(layer: Layer) -> int:
    """Lama intro/outro: gambar default 3 dtk; video sampai habis; keduanya maks. 15 dtk."""
    if layer.kind == "image":
        return min(layer.duration_ms or BUMPER_IMAGE_MS, BUMPER_MAX_MS)
    left = max(0, (layer.asset_duration_ms or 0) - layer.trim_start_ms)
    return min(layer.duration_ms or left, left, BUMPER_MAX_MS)


def span_in_window(layer: Layer, clip_ms: int, offset_ms: int,
                   window_ms: int) -> tuple[int, int, int] | None:
    """(mulai, lama, titik potong file) lapisan di jendela render; None bila di luar jendela.

    `offset_ms` = awal jendela render relatif awal Klip (0 untuk render final).
    """
    end = layer.start_ms + layer.duration_ms if layer.duration_ms else clip_ms
    end = min(end, clip_ms)
    source_ms = layer.asset_duration_ms if layer.kind != "image" else None
    if source_ms is not None and not layer.loop:
        end = min(end, layer.start_ms + max(0, source_ms - layer.trim_start_ms))
    lo = max(layer.start_ms, offset_ms)
    hi = min(end, offset_ms + window_ms)
    if hi - lo < 1:
        return None
    seek = layer.trim_start_ms + (lo - layer.start_ms)
    if source_ms:
        seek %= source_ms
    return lo - offset_ms, hi - lo, seek


def _input_args(layer: Layer, span_ms: int, seek_ms: int) -> list[str]:
    if layer.kind == "image":
        return ["-loop", "1", "-framerate", str(FPS), "-t", _s(span_ms), "-i", str(layer.path)]
    loop = ["-stream_loop", "-1"] if layer.loop else []
    return [*loop, "-ss", _s(seek_ms), "-t", _s(span_ms), "-i", str(layer.path)]


def _silence(duration_ms: int, label: str) -> str:
    return f"anullsrc=r={RATE}:cl=stereo,atrim=0:{_s(duration_ms)},{AUDIO_FORMAT}[{label}]"


def _overlay_video(index: int, layer: Layer, start_ms: int, span_ms: int, below: str,
                   above: str, canvas: tuple[int, int] = (OUT_W, OUT_H)) -> list[str]:
    out_w, out_h = canvas
    if layer.fit == "full":
        scale = (f"scale={out_w}:{out_h}:force_original_aspect_ratio=increase,"
                 f"crop={out_w}:{out_h}")
        position = "x=0:y=0"
    else:
        scale = f"scale={_even(out_w * layer.width_pct / 100)}:-2"
        position = (f"x={round(out_w * layer.x_pct / 100)}-w/2:"
                    f"y={round(out_h * layer.y_pct / 100)}-h/2")
    label = f"ov{index}"
    return [
        f"[{index}:v]setpts=PTS-STARTPTS+{_s(start_ms)}/TB,{scale},setsar=1,format=rgba[{label}]",
        (f"[{below}][{label}]overlay={position}:eof_action=pass:"
        f"enable='between(t,{_s(start_ms)},{_s(start_ms + span_ms)})'[{above}]"),
    ]


def _bumper(index: int, layer: Layer, duration_ms: int, name: str,
            canvas: tuple[int, int] = (OUT_W, OUT_H)) -> list[str]:
    out_w, out_h = canvas
    length = _s(duration_ms)
    video = (
        f"[{index}:v]setpts=PTS-STARTPTS,"
        f"scale={out_w}:{out_h}:force_original_aspect_ratio=decrease,"
        f"pad={out_w}:{out_h}:(ow-iw)/2:(oh-ih)/2,fps={FPS},"
        f"tpad=stop_mode=clone:stop_duration={length},trim=0:{length},setpts=PTS-STARTPTS,"
        f"format=yuv420p,setsar=1[{name}v]"
    )
    if layer.kind == "video" and layer.has_audio and layer.volume_pct > 0:
        audio = (f"[{index}:a]{AUDIO_FORMAT},volume={layer.volume_pct / 100:.2f},apad,"
                 f"atrim=0:{length},asetpts=PTS-STARTPTS[{name}a]")
    else:
        audio = _silence(duration_ms, f"{name}a")
    return [video, audio]


CUT_FADE_S = 0.01  # fade sangat pendek di tiap sambungan agar audio tidak "klik"


@dataclass(frozen=True)
class KeptPiece:
    """Potongan video utama dalam nomor frame input [first, last) pada 30 fps."""

    first: int
    last: int
    speed: float = 1.0
    transition: str = "none"  # ke potongan berikutnya: none | fade_black | fade_white

    @property
    def out_frames(self) -> int:
        """Jumlah frame di hasil setelah kecepatan diterapkan."""
        return max(1, round((self.last - self.first) / self.speed))


def keep_frames(keep: Sequence[tuple[int, int]]) -> list[KeptPiece]:
    """Potongan (ms relatif awal input) → nomor frame; kecepatan & transisi ikut (`cuts.Piece`)."""
    out = []
    for p in keep:
        first, last = round(p[0] * FPS / 1000), round(p[1] * FPS / 1000)
        if last > first:
            out.append(KeptPiece(first, last, speed_of(p), transition_of(p)))
    return out


FADE_COLOR = {"fade_black": "black", "fade_white": "white"}


def _cut_main(frames: Sequence[KeptPiece], input_ms: int, main_has_audio: bool) -> list[str]:
    """[v0] + audio sumber → [vcut][acut]: potong tiap bagian, atur kecepatan & transisi, lalu
    sambung. Panjang audio tiap bagian dipaksa sama dengan videonya agar A/V tetap sinkron."""
    count = len(frames)
    audio = (f"[0:a]{AUDIO_FORMAT},apad,atrim=0:{_s(input_ms)}" if main_has_audio
             else f"anullsrc=r={RATE}:cl=stereo,atrim=0:{_s(input_ms)},{AUDIO_FORMAT}")
    parts = [
        f"[v0]fps={FPS},split={count}" + "".join(f"[cv{i}]" for i in range(count)),
        f"{audio},asplit={count}" + "".join(f"[ca{i}]" for i in range(count)),
    ]
    for i, k in enumerate(frames):
        length = k.out_frames / FPS
        half = min(TRANSITION_MS / 2000, length / 2)
        fade_in = FADE_COLOR.get(frames[i - 1].transition) if i > 0 else None
        fade_out = FADE_COLOR.get(k.transition) if i < count - 1 else None
        # batas video di tengah antar-frame agar pembulatan tidak menambah/membuang satu frame
        video = (f"[cv{i}]trim=start={max(0.0, (k.first - 0.5) / FPS):.6f}:"
                 f"end={(k.last - 0.5) / FPS:.6f},setpts=PTS-STARTPTS")
        if k.speed != 1:
            video += f",setpts=PTS/{k.speed:g},fps={FPS},trim=end_frame={k.out_frames}"
        if fade_in:
            video += f",fade=t=in:st=0:d={half:.3f}:color={fade_in}"
        if fade_out:
            video += f",fade=t=out:st={length - half:.6f}:d={half:.3f}:color={fade_out}"
        parts.append(f"{video}[kv{i}]")
        sound = (f"[ca{i}]atrim=start={k.first / FPS:.6f}:end={k.last / FPS:.6f},"
                 "asetpts=PTS-STARTPTS")
        if k.speed != 1:
            sound += f",atempo={k.speed:g}"  # nada tetap; 0,5–2 cukup satu atempo
        sound += f",apad,atrim=end={length:.6f}"
        d_in = half if fade_in else CUT_FADE_S
        d_out = half if fade_out else CUT_FADE_S
        sound += (f",afade=t=in:d={d_in:.3f},"
                  f"afade=t=out:st={max(0.0, length - d_out):.6f}:d={d_out:.3f}[ka{i}]")
        parts.append(sound)
    joined = "".join(f"[kv{i}][ka{i}]" for i in range(count))
    parts.append(f"{joined}concat=n={count}:v=1:a=1[vcut][acut]")
    return parts


def build(layout_filter: str, layers: Sequence[Layer], *, clip_ms: int, window_ms: int,
          offset_ms: int = 0, main_has_audio: bool = True, source_volume_pct: int = 100,
          source_gain_db: float = 0.0,
          ass_filter: str | None = None, bumpers: bool = True,
          keep: Sequence[tuple[int, int]] | None = None,
          canvas: tuple[int, int] = (OUT_W, OUT_H)) -> Composite:
    """`layout_filter` berlabel keluaran `[vout]`; `layers` sudah urut `sort_order`.

    `keep` = bagian video utama yang dipakai (ms relatif awal input). Bila diisi, waktu lapisan
    dan `ass_filter` mengacu ke waktu hasil setelah dipotong. `source_gain_db` menyamakan volume
    video utama (`media/loudness.py`); `source_volume_pct` pilihan Pengguna berlaku di atasnya.
    """
    base = layout_filter.removesuffix("[vout]")
    parts = [f"{base}[v0]"]
    inputs: list[str] = []
    index = 0
    video = "v0"
    audio_labels: list[str] = []
    main_audio = "0:a" if main_has_audio else None

    if keep:
        frames = keep_frames(keep)
        parts += _cut_main(frames, max(b for _, b in keep), main_has_audio)
        window_ms = round(sum(k.out_frames for k in frames) * 1000 / FPS)
        video, main_audio = "vcut", "acut"

    if main_audio:
        parts.append(
            f"[{main_audio}]{AUDIO_FORMAT},volume={source_gain_db:.2f}dB,"
            f"volume={source_volume_pct / 100:.2f},apad,"
            f"atrim=0:{_s(window_ms)},asetpts=PTS-STARTPTS[a0]")
    else:
        parts.append(_silence(window_ms, "a0"))

    for layer in layers:
        if layer.role not in ("overlay", "audio"):
            continue
        span = span_in_window(layer, clip_ms, offset_ms, window_ms)
        if span is None:
            continue
        start, length, seek = span
        sounds = (layer.volume_pct > 0
                  and (layer.role == "audio" or (layer.kind == "video" and layer.has_audio)))
        if layer.role == "audio" and not sounds:
            continue
        index += 1
        inputs += _input_args(layer, length, seek)
        if layer.role == "overlay":
            above = f"v{index}"
            parts += _overlay_video(index, layer, start, length, video, above, canvas)
            video = above
        if sounds:
            label = f"a{index}"
            parts.append(
                f"[{index}:a]{AUDIO_FORMAT},volume={layer.volume_pct / 100:.2f},"
                f"adelay={start}:all=1[{label}]")
            audio_labels.append(label)

    finish = f"{ass_filter}," if ass_filter else ""
    parts.append(f"[{video}]{finish}fps={FPS},format=yuv420p,setsar=1[mainv]")
    if audio_labels:
        mix = "".join(f"[{label}]" for label in ["a0", *audio_labels])
        parts.append(f"{mix}amix=inputs={len(audio_labels) + 1}:duration=first:normalize=0,"
                     f"{LIMITER},{AUDIO_FORMAT}[maina]")
    else:
        parts.append(f"[a0]{LIMITER},{AUDIO_FORMAT}[maina]")

    segments = ["[mainv][maina]"]
    intro_ms = extra_ms = 0
    if bumpers:
        for role in ("intro", "outro"):
            layer = next((item for item in layers if item.role == role), None)
            if layer is None:
                continue
            length = bumper_duration_ms(layer)
            if length < 1:
                continue
            index += 1
            inputs += _input_args(layer, length, layer.trim_start_ms)
            parts += _bumper(index, layer, length, role, canvas)
            extra_ms += length
            if role == "intro":
                intro_ms = length
                segments.insert(0, f"[{role}v][{role}a]")
            else:
                segments.append(f"[{role}v][{role}a]")

    if len(segments) > 1:
        parts.append(f"{''.join(segments)}concat=n={len(segments)}:v=1:a=1[vout][aout]")
    else:
        parts += ["[mainv]null[vout]", "[maina]anull[aout]"]
    return Composite(inputs, ";".join(parts), intro_ms, window_ms + extra_ms)
