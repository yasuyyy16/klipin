"""Video faceless dari Naskah `approved`: suara per kalimat, gambar per adegan, render (FR-033).

Waktu adegan dibulatkan ke frame utuh supaya suara dan gambar tidak bergeser sepanjang video.
"""

import hashlib
import math
import re
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from klipin import animation, app_settings, assets, render_manifest, scripts, subtitles
from klipin.api.errors import ApiError
from klipin.db.models import Job, MediaAsset, Script, ScriptAnimation, ScriptVoice, SubtitleStyle
from klipin.media import hyperframes
from klipin.narration import split_sentences, word_times
from klipin.providers.llm import AnimatorUnavailable, get_scene_animator
from klipin.providers.tts import SpeakerUnavailable, get_speaker
from klipin.subtitles.styles import style_dict

FPS = 30
RATE = 48_000
SAMPLES_PER_FRAME = RATE // FPS
SENTENCE_GAP_MS = 200
SCENE_TAIL_MS = 400
RENDER_VERSION = 1  # naikkan bila tampilan hasil render berubah, agar video lama ditandai

MSG_NOT_APPROVED = "Setujui naskahnya dulu di Cek naskah."
MSG_VOICE_FIRST = "Buat suaranya dulu. Ada narasi yang belum punya suara."


def ms(frames: int) -> int:
    return round(frames * 1000 / FPS)


@dataclass(frozen=True)
class Sentence:
    text: str
    voice_key: str
    offset_ms: int  # dari awal adegan
    duration_ms: int


@dataclass(frozen=True)
class SceneTiming:
    start_frame: int
    frames: int
    sentences: list[Sentence]

    @property
    def start_ms(self) -> int:
        return ms(self.start_frame)

    @property
    def duration_ms(self) -> int:
        return ms(self.start_frame + self.frames) - self.start_ms


def voice_path(script_id: int, voice_key: str) -> Path:
    return scripts.script_dir(script_id) / "voice" / f"{voice_key}.wav"


def voice_key(voice: str, sentence: str) -> str:
    return hashlib.sha256(f"{voice}\n{sentence}".encode()).hexdigest()


def voice_for(session: Session, language: str) -> str:
    return app_settings.get(session, "tts_voices")[language]


def sentences_of(script: Script, voice: str) -> list[list[tuple[str, str]]]:
    """Per adegan: `(kalimat, voice_key)`."""
    return [[(s, voice_key(voice, s)) for s in split_sentences(scene["narration"])]
            for scene in script.scenes]


def timeline(session: Session, script: Script) -> list[SceneTiming] | None:
    """Waktu tiap adegan dari panjang suaranya; None bila ada suara yang belum dibuat."""
    durations = dict(session.execute(
        select(ScriptVoice.voice_key, ScriptVoice.duration_ms)
        .where(ScriptVoice.script_id == script.id)).all())
    scenes: list[SceneTiming] = []
    start = 0
    for pairs in sentences_of(script, voice_for(session, script.language)):
        sentences, offset = [], 0
        for text, key in pairs:
            if key not in durations or not voice_path(script.id, key).is_file():
                return None
            sentences.append(Sentence(text, key, offset, durations[key]))
            offset += durations[key] + SENTENCE_GAP_MS
        if not sentences:
            return None
        length = offset - SENTENCE_GAP_MS + SCENE_TAIL_MS
        frames = math.ceil(length * FPS / 1000)
        scenes.append(SceneTiming(start, frames, sentences))
        start += frames
    return scenes or None


def scene_pcm(script_id: int, scene: SceneTiming) -> bytes:
    """Suara satu adegan (PCM 16-bit mono 48 kHz), tepat sepanjang frame adegannya."""
    size = scene.frames * SAMPLES_PER_FRAME * 2
    track = bytearray(size)
    for s in scene.sentences:
        with wave.open(str(voice_path(script_id, s.voice_key))) as wav:
            data = wav.readframes(wav.getnframes())
        at = s.offset_ms * (RATE // 1000) * 2
        data = data[:size - at]
        track[at:at + len(data)] = data
    return bytes(track)


def write_wav(target: Any, pcm: bytes) -> None:
    with wave.open(target, "wb") as wav:
        wav.setnchannels(1)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes(pcm)


def scene_lines(scene: SceneTiming, style: dict[str, Any]) -> list[subtitles.SubtitleLine]:
    """Baris subtitle satu adegan, waktunya relatif terhadap awal video."""
    items = [(i, word) for i, s in enumerate(scene.sentences)
             for word in word_times(s.text, scene.start_ms + s.offset_ms, s.duration_ms)]
    return subtitles.group_words(items, mode=style["mode"],
                                 max_words_per_line=style["max_words_per_line"],
                                 max_chars_per_line=style["max_chars_per_line"])


def style_of(session: Session, script: Script) -> dict[str, Any]:
    style = (session.get(SubtitleStyle, script.subtitle_style_id)
             if script.subtitle_style_id else None)
    if style is None:
        name = app_settings.get(session, "default_subtitle_style")
        style = session.scalar(select(SubtitleStyle).where(SubtitleStyle.name == name))
    if style is None:
        style = session.scalars(select(SubtitleStyle).order_by(SubtitleStyle.id)).first()
    return style_dict(style)


@dataclass(frozen=True)
class Visual:
    """Gambar adegan: file pustaka (`image`/`video`) atau animasi buatan LLM (`animation`)."""

    kind: str
    path: Path
    asset: MediaAsset | None = None
    animation: ScriptAnimation | None = None


def animation_path(script_id: int, animation_id: int) -> Path:
    return scripts.script_dir(script_id) / "animation" / f"{int(animation_id)}.mp4"


def scene_visuals(session: Session, script: Script) -> list[Visual | None]:
    def ids(key: str) -> set[int]:
        return {s[key] for s in script.scenes if s.get(key)}

    files = {a.id: a for a in session.scalars(
        select(MediaAsset).where(MediaAsset.id.in_(ids("asset_id"))))}
    animations = {a.id: a for a in session.scalars(select(ScriptAnimation).where(
        ScriptAnimation.script_id == script.id, ScriptAnimation.id.in_(ids("animation_id"))))}
    out: list[Visual | None] = []
    for scene in script.scenes:
        if asset := files.get(scene.get("asset_id")):
            out.append(Visual(asset.kind, assets.file_path(asset.id, asset.ext), asset=asset))
        elif item := animations.get(scene.get("animation_id")):
            out.append(Visual("animation", animation_path(script.id, item.id), animation=item))
        else:
            out.append(None)
    return out


def render_key(session: Session, script: Script) -> str:
    """Hash semua yang menentukan isi video; berubah = video lama perlu dirender ulang."""
    voice = voice_for(session, script.language)
    return render_manifest.sha256_json({
        "version": RENDER_VERSION,
        "scenes": [{"voices": [key for _, key in pairs], "asset_id": scene.get("asset_id"),
                    **({"animation_id": scene["animation_id"]} if scene.get("animation_id") else {})}
                   for scene, pairs in zip(script.scenes, sentences_of(script, voice), strict=True)],
        # nama gaya tidak mengubah tampilan, isinya yang menentukan
        "style": {k: v for k, v in style_of(session, script).items()
                  if k not in ("id", "name", "is_builtin")},
    })


def failure_message(detail: str) -> str:
    """Pesan untuk Pengguna dari `SpeakerError.detail`; isi balasan penyedia hanya masuk log."""
    if m := re.match(r"HTTP (\d{3})", detail):
        code = int(m[1])
        if code == 429:
            return ("Penyedia suara membatasi jumlah permintaan (HTTP 429). Tunggu sebentar, lalu "
                    "coba lagi. Suara yang sudah jadi tidak dibuat ulang.")
        if code in (401, 403):
            return f"Penyedia suara menolak API key (HTTP {code}). Cek API key LLM di Pengaturan."
        return (f"Penyedia suara gagal membacakan narasi (HTTP {code}). Coba lagi, atau cek nama "
                "suaranya di Pengaturan. Suara yang sudah jadi tidak dibuat ulang.")
    if re.fullmatch(r"\w+(Error|Timeout)", detail):
        return ("Penyedia suara tidak menjawab. Pastikan 9Router aktif, lalu coba lagi. Suara yang "
                "sudah jadi tidak dibuat ulang.")
    return "Balasan penyedia suara bukan audio. Cek nama suaranya di Pengaturan."


def _get_approved(session: Session, script_id: int) -> Script:
    script = scripts.get_idle(session, script_id)
    if script.status != "approved":
        raise ApiError(409, "INVALID_STATE", MSG_NOT_APPROVED)
    return script


def animation_failure(detail: str) -> str:
    """Pesan singkat untuk Pengguna dari `AnimatorError.detail`."""
    if m := re.match(r"HTTP (\d{3})", detail):
        return f"penyedia LLM membalas HTTP {m[1]}"
    if re.fullmatch(r"\w+(Error|Timeout)", detail):
        return "penyedia LLM tidak menjawab"
    return "balasan AI tidak bisa dipakai"


def _start(session: Session, script_id: int, job_type: str, heavy: int,
           checkpoint: dict[str, Any] | None = None) -> Job:
    job = Job(job_type=job_type, script_id=script_id, is_heavy=heavy, checkpoint=checkpoint)
    session.add(job)
    try:
        session.commit()
    except IntegrityError as exc:  # klik kedua kalah cepat; dijaga ux_jobs_script_active
        session.rollback()
        raise ApiError(409, "INVALID_STATE", scripts.MSG_PRODUCING) from exc
    session.refresh(job)
    return job


def start_voice(session: Session, script_id: int) -> Job:
    script = _get_approved(session, script_id)
    voice = voice_for(session, script.language)
    for number, pairs in enumerate(sentences_of(script, voice), start=1):
        if not pairs:
            raise ApiError(409, "INVALID_STATE", f"Narasi adegan {number} tidak berisi kata yang "
                           "bisa dibacakan. Buka lagi naskahnya, lalu perbaiki.")
    try:
        get_speaker(session.get_bind())
    except SpeakerUnavailable as exc:
        raise ApiError(409, "SECRET_MISSING", str(exc)) from exc
    return _start(session, script_id, "voice_script", 0)


def start_animate(session: Session, script_id: int, scene: int | None, note: str) -> Job:
    script = _get_approved(session, script_id)
    if timeline(session, script) is None:
        raise ApiError(409, "INVALID_STATE", MSG_VOICE_FIRST)
    if scene is None:
        wanted = [i for i, v in enumerate(scene_visuals(session, script)) if v is None]
        if not wanted:
            raise ApiError(409, "INVALID_STATE", "Semua adegan sudah punya gambar atau animasi.")
    elif scene < len(script.scenes):
        wanted = [scene]
    else:
        raise ApiError(404, "NOT_FOUND", "Adegan tidak ditemukan.")
    if not hyperframes.available():
        raise ApiError(409, "INVALID_STATE", hyperframes.MSG_MISSING)
    try:
        get_scene_animator(session.get_bind())
    except AnimatorUnavailable as exc:
        raise ApiError(409, "SECRET_MISSING", str(exc)) from exc
    return _start(session, script_id, "animate_script", 1, {"scenes": wanted, "note": note})


def start_render(session: Session, script_id: int) -> Job:
    script = _get_approved(session, script_id)
    if timeline(session, script) is None:
        raise ApiError(409, "INVALID_STATE", MSG_VOICE_FIRST)
    empty = [str(i) for i, v in enumerate(scene_visuals(session, script), start=1) if v is None]
    if empty:
        raise ApiError(409, "INVALID_STATE",
                       f"Adegan {', '.join(empty)} belum punya gambar atau animasi.")
    return _start(session, script_id, "render_script", 1)


def set_visual(session: Session, script_id: int, index: int, asset_id: int | None) -> None:
    script = scripts.get_idle(session, script_id)
    if not 0 <= index < len(script.scenes):
        raise ApiError(404, "NOT_FOUND", "Adegan tidak ditemukan.")
    scripts.check_visual(session, asset_id)
    put_visual(script, index, asset_id=asset_id)
    session.commit()


def put_visual(script: Script, index: int, *, asset_id: int | None = None,
               animation_id: int | None = None) -> None:
    """Satu adegan punya satu visual: mengisi yang satu melepas yang lain."""
    script.scenes = [{**scene, "asset_id": asset_id, "animation_id": animation_id}
                     if i == index else scene for i, scene in enumerate(script.scenes)]


def set_options(session: Session, script_id: int, values: dict[str, Any]) -> None:
    """Gaya subtitle dan palet. Palet baru hanya dipakai animasi yang dibuat sesudahnya."""
    script = scripts.get_idle(session, script_id)
    style_id = values.get("subtitle_style_id")
    if style_id is not None and session.get(SubtitleStyle, style_id) is None:
        raise ApiError(404, "NOT_FOUND", "Gaya Subtitle tidak ditemukan.")
    for key, value in values.items():
        if key != "palette" or value is not None:
            setattr(script, key, value)
    session.commit()


def output_file(script: Script, column: str) -> Path | None:
    raw = getattr(script, column)
    return Path(raw) if raw and Path(raw).is_file() else None


def serialize(session: Session, script_id: int) -> dict[str, Any]:
    """Keadaan produksi satu Naskah untuk P-12."""
    script = scripts.get(session, script_id)
    timing = timeline(session, script)
    visuals = scene_visuals(session, script)
    job = session.scalars(select(Job).where(Job.script_id == script_id)
                          .order_by(Job.id.desc()).limit(1)).first()
    active = job is not None and job.status in ("queued", "running")
    video = output_file(script, "output_video_path")
    return {
        "id": script.id, "topic": script.topic, "title": script.title, "status": script.status,
        "language": script.language, "voice": voice_for(session, script.language),
        "subtitle_style_id": script.subtitle_style_id, "palette": script.palette,
        "palettes": [{"id": key, "label": label, "colors": colors}
                     for key, (label, colors) in animation.PALETTES.items()],
        "animator_problem": None if hyperframes.available() else hyperframes.MSG_MISSING,
        "voice_ready": timing is not None,
        "total_ms": sum(t.duration_ms for t in timing) if timing else None,
        "scenes": [{
            "narration": scene["narration"], "visual": scene["visual"],
            "asset": assets.serialize(v.asset) if v and v.asset else None,
            "animation": {"id": v.animation.id} if v and v.animation else None,
            "start_ms": timing[i].start_ms if timing else None,
            "duration_ms": timing[i].duration_ms if timing else None,
            # ganti suara = ganti alamat, agar pemutar tidak memakai suara lama
            "voice_version": (render_manifest.sha256_json(
                [s.voice_key for s in timing[i].sentences])[:12] if timing else None),
        } for i, (scene, v) in enumerate(zip(script.scenes, visuals, strict=True))],
        "active_job": ({k: getattr(job, k) for k in
                        ("id", "job_type", "status", "progress_pct", "stage")} if active else None),
        "last_error": job.error_message if job is not None and job.status == "failed" else None,
        "output": ({"filename": video.name, "duration_ms": script.output_duration_ms,
                    "rendered_at": script.rendered_at} if video else None),
        "outdated": video is not None and (
            timing is None or script.render_key != render_key(session, script)),
    }
