"""Job `voice_script`: suara per kalimat Naskah; kalimat yang sudah punya suara dilewati."""

import contextlib
import subprocess
import wave

from sqlalchemy import select
from sqlalchemy.orm import Session

from klipin import narration, script_video
from klipin.db.models import Script, ScriptVoice
from klipin.media.probe import ffmpeg_bin
from klipin.providers.tts import SpeakerError
from klipin.worker.context import JobContext
from klipin.worker.handlers import register

CONVERT_TIMEOUT_S = 60
_TRIM = "silenceremove=start_periods=1:start_threshold=-45dB:start_silence=0.05"
TRIM_BOTH = f"{_TRIM},areverse,{_TRIM},areverse"  # hening bawaan penyedia bisa hampir 1 detik
MSG_SILENT = "Penyedia suara mengirim audio kosong. Coba lagi, atau ganti suaranya di Pengaturan."


def _save(ctx: JobContext, audio: bytes, key: str) -> int:
    """Simpan sebagai WAV mono 48 kHz tanpa hening di ujung; mengembalikan durasinya."""
    target = script_video.voice_path(ctx.script_id, key)
    target.parent.mkdir(parents=True, exist_ok=True)
    temp = target.with_suffix(f".{ctx.id}.tmp")
    try:
        result = subprocess.run(
            [ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y", "-i", "pipe:0",
             "-af", TRIM_BOTH, "-ac", "1", "-ar", str(script_video.RATE), "-c:a", "pcm_s16le",
             "-f", "wav", str(temp)],
            input=audio, capture_output=True, timeout=CONVERT_TIMEOUT_S, check=False)
        if result.returncode != 0:
            ctx.log(result.stderr.decode(errors="replace")[-500:])
            raise RuntimeError("Audio dari penyedia suara tidak bisa dibaca. Coba lagi.")
        with wave.open(str(temp)) as wav:
            samples = wav.getnframes()
        if samples == 0:
            raise RuntimeError(MSG_SILENT)
        temp.replace(target)
    finally:
        temp.unlink(missing_ok=True)
    return -(-samples * 1000 // script_video.RATE)


@register("voice_script")
def run(ctx: JobContext) -> None:
    with Session(ctx.engine) as session:
        script = session.get(Script, ctx.script_id)
        if script is None or script.status != "approved":
            raise RuntimeError(script_video.MSG_NOT_APPROVED)
        language = script.language
        voice = script_video.voice_for(session, language)
        wanted = {key: text for pairs in script_video.sentences_of(script, voice)
                  for text, key in pairs}
        have = {k for k in session.scalars(select(ScriptVoice.voice_key)
                                           .where(ScriptVoice.script_id == ctx.script_id))
                if script_video.voice_path(ctx.script_id, k).is_file()}
    speaker = script_video.get_speaker(ctx.engine)
    done = len(wanted.keys() & have)
    for key, text in wanted.items():
        if key in have:
            continue
        ctx.progress(done * 100 // len(wanted), f"Membuat suara {done + 1}/{len(wanted)}")
        try:
            audio = speaker.speak(narration.spoken(text, language), voice)
        except SpeakerError as exc:
            raise RuntimeError(script_video.failure_message(exc.detail)) from exc
        duration = _save(ctx, audio, key)
        with Session(ctx.engine) as session:
            row = session.scalar(select(ScriptVoice).where(
                ScriptVoice.script_id == ctx.script_id, ScriptVoice.voice_key == key))
            if row is None:
                row = ScriptVoice(script_id=ctx.script_id, voice_key=key)
                session.add(row)
            row.duration_ms = duration
            session.commit()
        done += 1
        ctx.save_checkpoint({"voices_done": done})
    ctx.check_cancelled()
    _drop_unused(ctx, set(wanted))


def _drop_unused(ctx: JobContext, wanted: set[str]) -> None:
    with Session(ctx.engine) as session:
        for row in session.scalars(select(ScriptVoice).where(
                ScriptVoice.script_id == ctx.script_id)).all():
            if row.voice_key not in wanted:
                session.delete(row)
        session.commit()
    for path in script_video.voice_path(ctx.script_id, "x").parent.iterdir():
        if path.stem not in wanted:
            with contextlib.suppress(OSError):  # sedang diputar; dibersihkan Job berikutnya
                path.unlink()
