"""Job `render` (`purpose=final|preview`): potong rentang, filtergraph preset/jalur crop, burn ASS, H.264/AAC."""

import json
import re
import subprocess
import threading
import time
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import cv2
from sqlalchemy import Connection, text

from klipin import app_settings, assets, cuts, layouts, render_manifest, subtitles
from klipin import texts as clip_texts
from klipin.config import get_config
from klipin.db.models import utcnow
from klipin.layout import crop_path, frame_crop
from klipin.layout.face_detect import FaceDetector
from klipin.media import composite, ffmpeg, loudness, slices
from klipin.media.probe import ffmpeg_bin, probe_video
from klipin.worker.context import JobContext
from klipin.worker.handlers import register
from klipin.worker.process import JobCancelled, kill_tree

MSG_NO_SOURCE = "Video sumber tidak tersedia untuk render."
MSG_CLIP_MISSING = "Klip tidak ditemukan."
OUT_TIME_RE = re.compile(r"out_time_(?:us|ms)=(\d+)")
PREVIEW_DURATION_MS = 5000


def preview_video_path(klipin_home: Path, stream_id: int, clip_id: int) -> Path:
    """Lokasi MP4 pratinjau 5 detik milik satu Klip."""
    return klipin_home / "streams" / str(stream_id) / "previews" / f"clip_{clip_id}.mp4"


def slugify(value: str, fallback: str) -> str:
    """Normalisasi nama file lintas OS: huruf kecil, angka, dan tanda hubung."""
    normalized = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", normalized.lower()).strip("-")
    slug = slug[:60].strip("-")
    return slug or fallback


def output_stem(
    conn: Connection,
    clip: Any,
    stream: Any,
    channel_name: str | None,
    out_dir: Path,
) -> str:
    """Bangun nama file render `{tanggal}_{kanal}_{judul-slug}` tanpa menimpa Klip lain."""
    date_part = datetime.now(UTC).strftime("%Y-%m-%d")
    kanal = slugify(channel_name or str(stream["title"]), "stream")
    judul = slugify(str(clip["title"] or f"klip-{clip['id']}"), f"klip-{clip['id']}")
    base = f"{date_part}_{kanal}_{judul}"
    candidate = out_dir / f"{base}.mp4"
    owned_path = clip["output_video_path"]
    if candidate.exists() and str(candidate) != owned_path:
        return f"{base}_{clip['id']}"
    other = conn.execute(
        text("SELECT id FROM clips WHERE output_video_path = :p AND id <> :cid LIMIT 1"),
        {"p": str(candidate), "cid": clip["id"]},
    ).scalar()
    return f"{base}_{clip['id']}" if other is not None else base


def _video_dims(video: Path, db_w: Any, db_h: Any) -> tuple[int, int]:
    if db_w and db_h and int(db_w) > 0 and int(db_h) > 0:
        return int(db_w), int(db_h)
    cap = cv2.VideoCapture(str(video))
    try:
        w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
    finally:
        cap.release()
    if w <= 0 or h <= 0:
        raise RuntimeError("Dimensi video sumber tidak terbaca.")
    return w, h


def _podcast_turns(conn: Connection, stream_id: int, start_ms: int, end_ms: int) -> list[crop_path.Turn]:
    rows = conn.execute(
        text(
            "SELECT start_ms, end_ms, speaker FROM transcript_segments "
            "WHERE source_stream_id = :s AND end_ms > :a AND start_ms < :b ORDER BY start_ms, id"
        ),
        {"s": stream_id, "a": start_ms, "b": end_ms},
    ).all()
    turns: list[crop_path.Turn] = []
    for a, b, speaker in rows:
        if not speaker:
            continue
        t0 = max(0, int(a) - start_ms)
        t1 = max(t0 + 1, int(b) - start_ms)
        turns.append(crop_path.Turn(t0, t1, str(speaker)))
    return turns


def _build_layout_filter(
    ctx: JobContext,
    conn: Connection,
    clip: Any,
    stream: Any,
    preset: Any,
    video: Path,
    src_w: int,
    src_h: int,
    render_dir: Path,
    *,
    source_offset_ms: int = 0,
    full_clip_range: tuple[int, int] | None = None,
) -> str:
    code = str(preset["code"])
    params = preset["params"] or {}
    if code in ffmpeg.STATIC_PRESETS:
        _, raw_regions = layouts.effective_regions(conn, clip["id"])
        region_objs = [SimpleNamespace(**r) for r in raw_regions]
        plan = ffmpeg.plan_layout(code, region_objs, src_w, src_h, params)
        if plan.fallback_reason:
            ctx.log(f"Layout jatuh ke center_crop: {plan.fallback_reason}")
        return plan.filter

    ctx.progress(10, "Menganalisis posisi wajah")
    detector = FaceDetector()
    start_off = max(0, int(clip["start_ms"]) - source_offset_ms)
    end_off = max(1, int(clip["end_ms"]) - source_offset_ms)
    duration_ms = int(clip["end_ms"]) - int(clip["start_ms"])
    if code == "irl":
        samples = crop_path.sample_faces(
            video,
            start_off,
            end_off,
            detector.detect,
            should_cancel=ctx.cancel_event.is_set,
        )
        path = crop_path.irl_path(
            samples,
            src_w,
            src_h,
            max_pan_pct_per_s=float(params.get("max_pan_pct_per_s", 5.0)),
        )
        hard_cuts = False
    else:
        samples, multi_activity = crop_path.sample_faces_multi_activity(
            video,
            start_off,
            end_off,
            detector.detect,
            should_cancel=ctx.cancel_event.is_set,
        )
        turns = _podcast_turns(conn, stream["id"], clip["start_ms"], clip["end_ms"])
        path, _, active_source = crop_path.auto_podcast_path(
            samples,
            multi_activity,
            turns,
            src_w,
            src_h,
            switch_hold_ms=int(params.get("switch_hold_ms", 1500)),
        )
        if active_source == "transcript" and full_clip_range is not None:
            full_turns = _podcast_turns(conn, stream["id"], full_clip_range[0], full_clip_range[1])
            path = crop_path.podcast_path(
                samples,
                turns,
                src_w,
                src_h,
                switch_hold_ms=int(params.get("switch_hold_ms", 1500)),
                speaker_faces=crop_path.speaker_faces_for_turns(full_turns),
            )
        hard_cuts = True

    cmd_file = render_dir / f"clip_{clip['id']}_{ctx.purpose}_{ctx.id}_cmd.txt"
    cmd_file.write_text(
        crop_path.sendcmd_text(path, duration_ms, hard_cuts=hard_cuts),
        encoding="utf-8",
    )
    return crop_path.filter_for_path(path, cmd_file)


def _chain_ass(layout_filter: str, ass_path: Path) -> str:
    fonts_dir = subtitles.default_fonts_dir()
    ass_flt = subtitles.ffmpeg_ass_filter(ass_path, fonts_dir)
    if layout_filter.endswith("[vout]"):
        base = layout_filter[: -len("[vout]")] + "[vlayout]"
    else:
        base = f"{layout_filter}[vlayout]"
    return f"{base};[vlayout]{ass_flt}[vout]"


def _run_ffmpeg(ctx: JobContext, args: list[str], duration_ms: int, tmp_mp4: Path, *,
                span: tuple[int, int] = (15, 95), stage: str = "Merender video") -> None:
    """Jalankan FFmpeg sambil menulis progres Job di rentang persen `span`."""
    proc = subprocess.Popen(
        args,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    stderr_lines: list[str] = []
    low, high = span
    last_pct = low

    def read_stdout() -> None:
        nonlocal last_pct
        assert proc.stdout is not None
        for line in proc.stdout:
            m = OUT_TIME_RE.match(line.strip())
            if not m:
                continue
            out_us = int(m.group(1))
            pct = low + min(high - low,
                            round(out_us / max(1, duration_ms * 1000) * (high - low)))
            if pct >= last_pct + 2:
                last_pct = pct
                try:
                    ctx.progress(pct, stage)
                except JobCancelled:
                    return

    def read_stderr() -> None:
        assert proc.stderr is not None
        for line in proc.stderr:
            stripped = line.strip()
            if stripped:
                stderr_lines.append(stripped)
                if len(stderr_lines) > 100:
                    del stderr_lines[:-100]

    t_out = threading.Thread(target=read_stdout, daemon=True)
    t_err = threading.Thread(target=read_stderr, daemon=True)
    t_out.start()
    t_err.start()

    try:
        while proc.poll() is None:
            if ctx.cancel_event.is_set():
                kill_tree(proc)
                t_out.join(timeout=2)
                t_err.join(timeout=2)
                tmp_mp4.unlink(missing_ok=True)
                raise JobCancelled
            time.sleep(0.25)
    finally:
        t_out.join(timeout=5)
        t_err.join(timeout=5)

    if proc.returncode != 0:
        tmp_mp4.unlink(missing_ok=True)
        for line in stderr_lines[-20:]:
            ctx.log(line)
        msg = (stderr_lines[-1] if stderr_lines else f"FFmpeg keluar dengan kode {proc.returncode}")[:500]
        raise RuntimeError(msg)


def _parse_json(val: Any) -> Any:
    return json.loads(val) if isinstance(val, str) else val


def _load_render_inputs(ctx: JobContext) -> tuple[dict[str, Any], Any, dict[str, Any], str | None, Any, Path]:
    with ctx.engine.connect() as conn:
        if ctx.clip_id is None:
            raise RuntimeError(MSG_CLIP_MISSING)
        clip_row = conn.execute(text("SELECT * FROM clips WHERE id = :id"), {"id": ctx.clip_id}).mappings().first()
        if clip_row is None:
            raise RuntimeError(MSG_CLIP_MISSING)
        clip = dict(clip_row)
        clip["subtitle_overrides"] = _parse_json(clip.get("subtitle_overrides"))
        clip["translated_lines"] = _parse_json(clip.get("translated_lines"))
        clip["segments"] = _parse_json(clip.get("segments"))
        stream = conn.execute(
            text("SELECT * FROM source_streams WHERE id = :id"), {"id": clip["source_stream_id"]}
        ).mappings().first()
        if stream is None or stream["source_deleted_at"] or not stream["video_path"]:
            raise RuntimeError(MSG_NO_SOURCE)
        video = Path(str(stream["video_path"]))
        if not video.is_file():
            raise RuntimeError(MSG_NO_SOURCE)
        channel_name = (
            conn.execute(text("SELECT name FROM channels WHERE id = :id"), {"id": stream["channel_id"]}).scalar()
            if stream["channel_id"]
            else None
        )
        preset_row = conn.execute(
            text("SELECT * FROM layout_presets WHERE id = :id"), {"id": clip["layout_preset_id"]}
        ).mappings().first()
        preset = dict(preset_row)
        preset["params"] = _parse_json(preset.get("params")) or {}
        style = conn.execute(
            text("SELECT * FROM subtitle_styles WHERE id = :id"), {"id": clip["subtitle_style_id"]}
        ).mappings().first()
        out_setting = app_settings.value(conn, "output_dir")
    return clip, stream, preset, channel_name, style, out_setting


def _render_parts(
    clip: dict[str, Any], parts: list[cuts.Part], ctx: JobContext
) -> tuple[list[cuts.Part], int]:
    """(potongan sumber yang dirender, posisinya di waktu hasil). Pratinjau = 5 detik."""
    if ctx.purpose == "final":
        return parts, 0
    raw_at = int(clip["start_ms"]) if ctx.preview_at_ms is None else int(ctx.preview_at_ms)
    latest = max(0, cuts.total_ms(parts) - PREVIEW_DURATION_MS)
    offset = max(0, min(cuts.to_output(parts, raw_at), latest))
    return cuts.window(parts, offset, offset + PREVIEW_DURATION_MS), offset


@register("render")
def run(ctx: JobContext) -> None:
    if ctx.purpose not in ("final", "preview"):
        raise RuntimeError(f"Tujuan render tidak didukung: {ctx.purpose}")

    ctx.progress(5, "Menyiapkan layout & subtitle")
    clip, stream, preset, channel_name, style, out_setting = _load_render_inputs(ctx)
    raw_video = Path(str(stream["video_path"]))
    cfg = get_config()
    render_dir = cfg.klipin_home / "streams" / str(stream["id"]) / "render"
    render_dir.mkdir(parents=True, exist_ok=True)
    parts = cuts.of(clip["start_ms"], clip["end_ms"], clip.get("segments"))
    selected, output_offset_ms = _render_parts(clip, parts, ctx)
    kept = cuts.merge(selected)
    render_start_ms, render_end_ms = cuts.bounds(kept)
    # kecepatan bukan 1x juga butuh graf potong, walau hanya satu potongan
    has_cuts = len(kept) > 1 or any(cuts.speed_of(p) != 1 for p in kept)
    clip_window = {**clip, "start_ms": render_start_ms, "end_ms": render_end_ms}

    if slices.is_audio_only_source(raw_video):
        ctx.progress(8, "Mengunduh potongan video klip")
        clip_slice = slices.ensure_clip_slice(
            int(stream["id"]),
            stream["source_url"],
            render_start_ms,
            render_end_ms,
            duration_ms=stream["duration_ms"],
            should_cancel=ctx.cancel_event.is_set,
        )
        render_video = clip_slice.path
        source_offset_ms = clip_slice.start_ms
    else:
        render_video = raw_video
        source_offset_ms = 0

    with ctx.engine.connect() as conn:
        overrides = clip.get("subtitle_overrides") or {}
        subtitles_enabled = not (isinstance(overrides, dict) and overrides.get("enabled") is False)
        clip_ns = SimpleNamespace(**clip)
        built = subtitles.build_subtitles(conn, clip_ns, style) if subtitles_enabled else None
        render_lines = (
            [
                ln
                for ln in built.lines
                if int(ln.end_ms) > render_start_ms and int(ln.start_ms) < render_end_ms
            ]
            if built is not None
            else []
        )
        src_w, src_h = _video_dims(render_video, stream["video_width"], stream["video_height"])
        canvas = ffmpeg.CANVAS[clip["aspect_ratio"]]
        if clip["aspect_ratio"] == "16:9":  # FR-031: Preset Layout diabaikan
            area = frame_crop.fit(_parse_json(clip["frame_crop"]), src_w, src_h)
            layout_filter = ffmpeg.plan_frame(area, src_w, src_h).filter
        else:
            layout_filter = _build_layout_filter(
                ctx,
                conn,
                clip_window,
                stream,
                preset,
                render_video,
                src_w,
                src_h,
                render_dir,
                source_offset_ms=source_offset_ms,
                full_clip_range=(int(clip["start_ms"]), int(clip["end_ms"])),
            )
        layers = assets.render_layers(conn, int(clip["id"]))
        text_items = clip_texts.clip_texts(conn, int(clip["id"]))
        if ctx.purpose == "final":
            out_dir = app_settings.output_dir(cfg.klipin_home, out_setting)
            out_dir.mkdir(parents=True, exist_ok=True)
            stem = output_stem(conn, clip, stream, channel_name, out_dir)
            out_mp4 = out_dir / f"{stem}.mp4"
            out_srt = out_dir / f"{stem}.srt"
            tmp_mp4 = out_dir / f".{stem}.tmp_{ctx.id}.mp4"
        else:
            out_mp4 = preview_video_path(cfg.klipin_home, int(stream["id"]), int(clip["id"]))
            out_mp4.parent.mkdir(parents=True, exist_ok=True)
            out_srt = None
            tmp_mp4 = out_mp4.parent / f".clip_{clip['id']}.tmp_{ctx.id}.mp4"

    if has_cuts and built is not None:  # subtitle mengikuti video yang sudah dipotong
        render_lines = cuts.remap_lines(built.lines, kept)
    ass_file = None
    with_subtitles = subtitles_enabled and built is not None
    if with_subtitles or text_items:
        ass_file = render_dir / f"clip_{clip['id']}_{ctx.purpose}_{ctx.id}.ass"
        ass_body = subtitles.to_ass(
            render_lines if with_subtitles else [],
            style,
            clip_start_ms=0 if has_cuts else render_start_ms,
            mode=built.mode if built is not None else None,
            position_x_pct=overrides.get("position_x_pct") if isinstance(overrides, dict) else None,
            position_y_pct=overrides.get("position_y_pct") if isinstance(overrides, dict) else None,
            canvas=canvas,
        )
        # teks bebas memakai waktu hasil; jendela pratinjau dimulai di `output_offset_ms`
        ass_file.write_text(clip_texts.add_to_ass(ass_body, text_items, output_offset_ms, canvas),
                            encoding="utf-8")

    duration_ms = max(1, cuts.total_ms(kept))
    input_ms = render_end_ms - render_start_ms
    start_s = max(0, render_start_ms - source_offset_ms) / 1000
    duration_s = duration_ms / 1000

    volume = int(clip.get("source_volume_pct", 100))
    # Pratinjau 5 detik memakai ukuran seluruh Klip agar volumenya sama dengan hasil final.
    whole = (render_start_ms, render_end_ms) if source_offset_ms else (clip["start_ms"], clip["end_ms"])
    gain = None if volume == 0 else loudness.gain_db(
        render_video, *(max(0, int(ms) - source_offset_ms) for ms in whole))
    audio_args: list[str] = []
    if has_cuts or layers or volume != 100:  # ada editan: graf komposit (FR-028, FR-029)
        edit = composite.build(
            layout_filter,
            layers,
            clip_ms=cuts.total_ms(parts),
            window_ms=duration_ms,
            offset_ms=output_offset_ms,
            keep=([cuts.piece(p, p[0] - render_start_ms, p[1] - render_start_ms) for p in kept]
                  if has_cuts else None),
            main_has_audio=probe_video(render_video).has_audio,
            source_volume_pct=volume,
            source_gain_db=gain or 0.0,
            ass_filter=(subtitles.ffmpeg_ass_filter(ass_file, subtitles.default_fonts_dir())
                        if ass_file else None),
            bumpers=ctx.purpose == "final",
            canvas=canvas,
        )
        # `-t` jadi opsi input agar tidak memotong intro/outro di keluaran
        inputs = ["-ss", f"{start_s:.3f}", "-t", f"{input_ms / 1000:.3f}", "-i",
                  str(render_video),
                  *edit.input_args]
        filtergraph, audio_map = edit.filtergraph, "[aout]"
        intro_ms, total_ms = edit.intro_ms, edit.total_ms
        output_limit_s = total_ms / 1000
    else:
        inputs = ["-ss", f"{start_s:.3f}", "-i", str(render_video)]
        filtergraph = _chain_ass(layout_filter, ass_file) if ass_file else layout_filter
        audio_map = "0:a?"
        if gain is not None:
            audio_args = ["-af", f"volume={gain:.2f}dB,{loudness.LIMITER}"]
        intro_ms, total_ms = 0, duration_ms
        output_limit_s = duration_s

    srt_text = None
    if ctx.purpose == "final":  # intro menggeser waktu subtitle di .srt
        if built is None:
            srt_text = ""
        elif has_cuts:
            srt_text = subtitles.to_srt(render_lines, clip_start_ms=-intro_ms)
        else:
            srt_text = subtitles.to_srt(built.lines, clip_start_ms=clip["start_ms"] - intro_ms)

    ctx.progress(15, "Merender pratinjau" if ctx.purpose == "preview" else "Merender video")
    ctx.log(f"render {ctx.purpose} klip #{clip['id']} -> {out_mp4.name}")
    args = [
        ffmpeg_bin(),
        "-hide_banner",
        "-loglevel",
        "error",
        "-nostats",
        "-progress",
        "pipe:1",
        "-y",
        *inputs,
        "-t",
        f"{output_limit_s:.3f}",
        "-filter_complex",
        filtergraph,
        "-map",
        "[vout]",
        "-map",
        audio_map,
        *audio_args,
        "-c:v",
        "libx264",
        "-preset",
        "veryfast",
        "-r",
        "30",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-movflags",
        "+faststart",
        str(tmp_mp4),
    ]
    _run_ffmpeg(ctx, args, total_ms, tmp_mp4)

    ctx.check_cancelled()
    tmp_mp4.replace(out_mp4)

    if ctx.purpose == "final" and out_srt is not None and srt_text is not None:
        out_srt.write_text(srt_text, encoding="utf-8")
        with ctx.engine.begin() as conn:
            now = utcnow()
            manifest = render_manifest.build_manifest(
                conn,
                int(clip["id"]),
                rendered_at=now,
                duration_ms=total_ms,
                width=canvas[0],
                height=canvas[1],
            )
            conn.execute(
                text(
                    "UPDATE clips SET status = 'rendered', output_video_path = :mp4, "
                    "output_srt_path = :srt, rendered_at = :now, render_error = NULL, "
                    "render_manifest = :manifest, updated_at = :now WHERE id = :id"
                ),
                {
                    "mp4": str(out_mp4),
                    "srt": str(out_srt),
                    "now": now,
                    "manifest": json.dumps(manifest, ensure_ascii=False),
                    "id": clip["id"],
                },
            )
    ctx.progress(100, "Selesai")
