"""Job `animate_script`: LLM menulis adegan, HyperFrames memeriksa dan merendernya (K-100).

LLM dipanggil paling banyak `PARALLEL` sekaligus di thread daemon, sedangkan render berjalan satu
per satu di thread Job. Adegan yang gagal tidak menghentikan yang lain.
"""

import queue
import shutil
import threading
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from klipin import animation, script_video, scripts
from klipin.db.models import Job, Script, ScriptAnimation
from klipin.media import hyperframes
from klipin.providers.llm import AnimationInput, AnimationSource, AnimatorError
from klipin.worker.context import JobContext
from klipin.worker.handlers import register
from klipin.worker.process import JobCancelled

PARALLEL = 3


class SceneFailed(Exception):
    """Satu adegan gagal; pesannya untuk Pengguna."""


@dataclass(frozen=True)
class Task:
    index: int
    frames: int
    inp: AnimationInput


def _load(ctx: JobContext) -> tuple[list[Task], str]:
    with Session(ctx.engine) as session:
        script = session.get(Script, ctx.script_id)
        if script is None or script.status != "approved":
            raise RuntimeError(script_video.MSG_NOT_APPROVED)
        timing = script_video.timeline(session, script)
        if timing is None:
            raise RuntimeError(script_video.MSG_VOICE_FIRST)
        visuals = script_video.scene_visuals(session, script)
        note = str(ctx.checkpoint.get("note") or "")
        colors = animation.PALETTES[script.palette][1]
        whole = "\n".join(f"{n}. {s['narration']}" for n, s in enumerate(script.scenes, start=1))
        tasks = []
        for i in ctx.checkpoint.get("scenes") or []:
            if not 0 <= i < len(script.scenes):
                continue
            scene, old = script.scenes[i], visuals[i].animation if visuals[i] else None
            tasks.append(Task(i, timing[i].frames, AnimationInput(
                number=i + 1, narration=scene["narration"], visual=scene["visual"],
                duration_s=round(timing[i].frames / animation.FPS, 2), colors=colors,
                script_text=whole, note=note,
                previous=AnimationSource(**old.source) if old and note else None)))
        return tasks, script.palette


def _write(ctx: JobContext, animator, task: Task, palette: str, folder: Path) -> AnimationSource:
    """Tulis satu adegan; masalah yang ditemukan dikirim balik ke LLM satu kali."""
    inp = task.inp
    fatal: list[str] = []
    for attempt in (1, 2):
        source = animator.animate(inp)
        ctx.check_cancelled()
        fatal, minor = animation.problems(source), []
        if not fatal:
            shutil.rmtree(folder, ignore_errors=True)
            animation.write_project(folder, source, task.frames, palette)
            fatal, minor = hyperframes.check(folder, ctx.cancel_event)
        if not fatal and (not minor or attempt == 2):
            return source
        inp = replace(inp, previous=source, errors=tuple(fatal + minor))
    raise hyperframes.HyperframesError("; ".join(fatal)[:600])


def _worker(ctx: JobContext, animator, palette: str, root: Path,
            todo: "queue.SimpleQueue[Task]", done: "queue.SimpleQueue") -> None:
    while not ctx.cancel_event.is_set():
        try:
            task = todo.get_nowait()
        except queue.Empty:
            return
        try:
            done.put((task, _write(ctx, animator, task, palette, root / str(task.index))))
        except Exception as exc:  # noqa: BLE001 - diteruskan ke thread Job
            done.put((task, exc))


def _reason(ctx: JobContext, task: Task, exc: Exception) -> str:
    if isinstance(exc, AnimatorError):
        ctx.log(f"adegan {task.index + 1}: {exc.detail}")
        return script_video.animation_failure(exc.detail)
    ctx.log(f"adegan {task.index + 1}: {exc}")
    return "animasinya rusak setelah dicoba dua kali"


def _save(ctx: JobContext, task: Task, source: AnimationSource, video: Path) -> None:
    with Session(ctx.engine) as session:
        script = session.get(Script, ctx.script_id)
        job = session.get(Job, ctx.id)
        if script is None or job is None or job.status != "running":
            raise JobCancelled
        row = ScriptAnimation(script_id=ctx.script_id, source=asdict(source), frames=task.frames)
        session.add(row)
        session.flush()
        target = script_video.animation_path(ctx.script_id, row.id)
        target.parent.mkdir(parents=True, exist_ok=True)
        video.replace(target)
        script_video.put_visual(script, task.index, animation_id=row.id)
        session.commit()


def _drop_unused(ctx: JobContext) -> None:
    with Session(ctx.engine) as session:
        script = session.get(Script, ctx.script_id)
        used = {s.get("animation_id") for s in script.scenes}
        for row in session.scalars(select(ScriptAnimation).where(
                ScriptAnimation.script_id == ctx.script_id)).all():
            if row.id not in used:
                path = script_video.animation_path(ctx.script_id, row.id)
                try:
                    path.unlink(missing_ok=True)
                except OSError:  # sedang diputar; dibersihkan Job berikutnya
                    continue
                session.delete(row)
        session.commit()


@register("animate_script")
def run(ctx: JobContext) -> None:
    tasks, palette = _load(ctx)
    animator = script_video.get_scene_animator(ctx.engine)
    root = scripts.script_dir(ctx.script_id) / f"animate-{ctx.id}"
    todo: queue.SimpleQueue[Task] = queue.SimpleQueue()
    done: queue.SimpleQueue = queue.SimpleQueue()
    for task in tasks:
        todo.put(task)
    failed: dict[int, str] = {}
    try:
        ctx.progress(0, "Menyiapkan mesin animasi")
        hyperframes.ensure_browser(root, ctx.cancel_event)
        for _ in range(min(PARALLEL, len(tasks))):
            threading.Thread(target=_worker, args=(ctx, animator, palette, root, todo, done),
                             name=f"animate-{ctx.id}", daemon=True).start()
        for finished in range(len(tasks)):
            ctx.progress(2 + 96 * finished // len(tasks),
                         f"Membuat animasi, {finished} dari {len(tasks)} adegan jadi")
            task, result = _wait(ctx, done)
            try:
                if isinstance(result, Exception):
                    raise result
                video = root / f"{task.index}.mp4"
                hyperframes.render(root / str(task.index), task.frames, video, ctx.cancel_event)
                _save(ctx, task, result, video)
            except JobCancelled:
                raise
            except Exception as exc:  # noqa: BLE001 - satu adegan gagal, sisanya lanjut
                failed[task.index] = _reason(ctx, task, exc)
            left = [i for i in ctx.checkpoint["scenes"] if i != task.index or i in failed]
            ctx.save_checkpoint({**ctx.checkpoint, "scenes": left})
        _drop_unused(ctx)
    finally:
        shutil.rmtree(root, ignore_errors=True)
    if failed:
        reasons = "; ".join(f"adegan {i + 1}: {why}" for i, why in sorted(failed.items()))
        raise RuntimeError(f"{len(failed)} dari {len(tasks)} animasi gagal dibuat ({reasons}). "
                           "Coba lagi hanya mengerjakan yang gagal.")


def _wait(ctx: JobContext, done: "queue.SimpleQueue") -> tuple[Task, AnimationSource | Exception]:
    while True:
        ctx.check_cancelled()
        try:
            return done.get(timeout=0.5)
        except queue.Empty:
            continue
