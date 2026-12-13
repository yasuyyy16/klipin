"""Job `render_script`: tiap adegan jadi segmen, digabung dengan narasinya jadi MP4 + .srt."""

import shutil
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from klipin import app_settings, assets, script_video, scripts, subtitles
from klipin.config import get_config
from klipin.db.models import Script, utcnow
from klipin.media import scenes as scene_media
from klipin.media.probe import ffmpeg_bin
from klipin.worker.context import JobContext
from klipin.worker.handlers import register
from klipin.worker.handlers.render import _run_ffmpeg, slugify
from klipin.worker.process import JobCancelled

MSG_SCENE = ("Adegan {} gagal dirender. Coba lagi, atau ganti gambar atau videonya. "
             "Detail ada di log Job.")
BASE_ARGS = ["-hide_banner", "-loglevel", "error", "-nostats", "-progress", "pipe:1", "-y"]


def _output_base(session: Session, script: Script) -> Path:
    """Path hasil tanpa ekstensi; render ulang mengganti filenya sendiri, bukan milik lain."""
    if script.output_video_path:
        return Path(script.output_video_path).with_suffix("")
    home = get_config().klipin_home
    folder = app_settings.output_dir(home, app_settings.get(session, "output_dir")) / "faceless"
    date = datetime.now(UTC).strftime("%Y-%m-%d")
    stem = f"{date}_{slugify(script.title or script.topic, 'video')}_{script.id}"
    base, n = folder / stem, 2
    while base.with_suffix(".mp4").exists() or session.scalar(
            select(Script.id).where(Script.output_video_path == str(base.with_suffix(".mp4")))):
        base, n = folder / f"{stem}_{n}", n + 1
    return base


@register("render_script")
def run(ctx: JobContext) -> None:
    with Session(ctx.engine, expire_on_commit=False) as session:
        script = session.get(Script, ctx.script_id)
        if script is None or script.status != "approved":
            raise RuntimeError(script_video.MSG_NOT_APPROVED)
        timing = script_video.timeline(session, script)
        if timing is None:
            raise RuntimeError(script_video.MSG_VOICE_FIRST)
        visuals = script_video.scene_assets(session, script)
        style = script_video.style_of(session, script)
        key = script_video.render_key(session, script)
        base = _output_base(session, script)
    for number, asset in enumerate(visuals, start=1):
        if asset is None or not assets.file_path(asset.id, asset.ext).is_file():
            raise RuntimeError(f"File gambar atau video untuk adegan {number} tidak ditemukan. "
                               "Pilih file lain untuk adegan itu.")

    # Folder dinamai dari `render_key`, jadi segmen dari isi naskah lain tidak pernah terpakai.
    root = scripts.script_dir(ctx.script_id) / "render"
    work = root / key[:16]
    work.mkdir(parents=True, exist_ok=True)
    total_frames = sum(t.frames for t in timing)
    all_lines: list[subtitles.SubtitleLine] = []
    parts: list[Path] = []
    for i, (scene, asset) in enumerate(zip(timing, visuals, strict=True)):
        lines = script_video.scene_lines(scene, style)
        all_lines += lines
        part = work / f"{i:03d}.mp4"
        parts.append(part)
        if part.is_file():
            continue
        low = 2 + 90 * scene.start_frame // total_frames
        high = 2 + 90 * (scene.start_frame + scene.frames) // total_frames
        stage = f"Merender adegan {i + 1}/{len(timing)}"
        ctx.progress(low, stage)
        ass = work / f"{i:03d}.ass"
        ass.write_text(subtitles.to_ass(lines, style, clip_start_ms=scene.start_ms),
                       encoding="utf-8")
        temp = work / f"{i:03d}.{ctx.id}.tmp.mp4"
        build = scene_media.image_args if asset.kind == "image" else scene_media.video_args
        args = build(assets.file_path(asset.id, asset.ext), scene.frames,
                     subtitles.ffmpeg_ass_filter(ass, subtitles.default_fonts_dir()), temp)
        try:
            _run_ffmpeg(ctx, [ffmpeg_bin(), *BASE_ARGS, *args], scene.duration_ms, temp,
                        span=(low, high), stage=stage)
        except RuntimeError as exc:  # baris terakhir FFmpeg sudah dicatat di log Job
            raise RuntimeError(MSG_SCENE.format(i + 1)) from exc
        temp.replace(part)
        ctx.save_checkpoint({"render_key": key, "scenes_done": i + 1})

    ctx.progress(93, "Menggabungkan video dan suara")
    voice = work / "narasi.wav"
    script_video.write_wav(str(voice), b"".join(
        script_video.scene_pcm(ctx.script_id, scene) for scene in timing))
    parts_list = work / "daftar.txt"
    parts_list.write_text("".join(f"file '{p.name}'\n" for p in parts), encoding="utf-8")
    total_ms = script_video.ms(total_frames)
    base.parent.mkdir(parents=True, exist_ok=True)
    temp = base.with_name(f"{base.name}.{ctx.id}.tmp.mp4")
    _run_ffmpeg(ctx, [ffmpeg_bin(), *BASE_ARGS, *scene_media.join_args(parts_list, voice, temp)],
                total_ms, temp, span=(93, 99), stage="Menggabungkan video dan suara")
    try:
        ctx.check_cancelled()
        _publish(ctx, temp, base, subtitles.to_srt(all_lines), total_ms, key)
    finally:
        temp.unlink(missing_ok=True)
    shutil.rmtree(root, ignore_errors=True)


def _publish(ctx: JobContext, temp: Path, base: Path, srt: str, total_ms: int, key: str) -> None:
    """Tukar hasil lama dengan yang baru; tidak terjadi bila Job dibatalkan di detik terakhir."""
    video, srt_path = base.with_suffix(".mp4"), base.with_suffix(".srt")
    with ctx.engine.begin() as conn:
        updated = conn.execute(text(
            "UPDATE scripts SET output_video_path = :mp4, output_srt_path = :srt, "
            "output_duration_ms = :ms, rendered_at = :now, render_key = :key, updated_at = :now "
            "WHERE id = :id AND EXISTS (SELECT 1 FROM jobs WHERE id = :job AND status = 'running')"),
            {"mp4": str(video), "srt": str(srt_path), "ms": total_ms, "now": utcnow(), "key": key,
             "id": ctx.script_id, "job": ctx.id}).rowcount
        if not updated:
            raise JobCancelled
        try:
            temp.replace(video)  # gagal = transaksi batal, video lama tetap tercatat
        except PermissionError as exc:
            raise RuntimeError("Video lama sedang dibuka aplikasi lain. Tutup dulu, lalu coba "
                               "lagi.") from exc
        srt_path.write_text(srt, encoding="utf-8")
