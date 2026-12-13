"""Alur otomatis video faceless: dari ide sampai terunggah, sesuai jadwal (FR-035, K-101).

Satu putaran (`automation_runs`) maju satu langkah tiap `advance`. Pekerjaan beratnya tetap Job
biasa; modul ini hanya memulai langkah berikutnya dan mencatat hasilnya. Semua langkah melihat
keadaan sebenarnya (naskah, suara, video, unggahan), jadi putaran yang terputus bisa dilanjutkan
tanpa mengulang yang sudah jadi.
"""

import threading
from datetime import datetime, timedelta
from typing import Any

import structlog
from sqlalchemy import Engine, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from klipin import app_settings, jobs, script_video, scripts
from klipin.api.errors import ApiError
from klipin.db.models import AutomationRun, Job, Script, Setting, utcnow
from klipin.media import hyperframes
from klipin.providers.llm import (
    AnimatorUnavailable,
    ScriptWriterUnavailable,
    get_scene_animator,
    get_script_writer,
)
from klipin.providers.tts import SpeakerUnavailable
from klipin.publishing import script_uploads

log = structlog.get_logger(__name__)
TICK_S = 3.0
LATE_LIMIT = timedelta(hours=12)
MAX_ATTEMPTS = 2
STEPS = ("idea", "script", "voice", "animate", "render", "approve", "upload", "done")
ACTIVE = ("queued", "running", "waiting")
HISTORY = 20
MSG_NO_IDEA = ("Daftar Ide kosong dan Tema kanal belum diisi. Tambah ide, atau isi temanya di "
               "pengaturan alur.")
MSG_SCRIPT_GONE = "Naskahnya sudah dihapus."
MSG_JOB_CANCELLED = "Job langkah ini dibatalkan."


class StepFailed(Exception):
    """Langkah gagal; pesannya untuk Pengguna. `final` = tidak dicoba lagi otomatis."""

    def __init__(self, message: str, *, final: bool = False) -> None:
        super().__init__(message)
        self.final = final


# ---------- jadwal ----------

def latest_slot(now: datetime, days: list[int], times: list[str]) -> datetime | None:
    """Jadwal terakhir yang sudah lewat, paling lama `LATE_LIMIT`; `now` = jam lokal PC."""
    slots = _slots(now - timedelta(days=1), 2, days, times)
    past = [s for s in slots if now - LATE_LIMIT <= s <= now]
    return max(past) if past else None


def next_slot(now: datetime, days: list[int], times: list[str]) -> datetime | None:
    future = [s for s in _slots(now, 8, days, times) if s > now]
    return min(future) if future else None


def _slots(start: datetime, count: int, days: list[int], times: list[str]) -> list[datetime]:
    out = []
    for offset in range(count):
        day = start + timedelta(days=offset)
        if day.weekday() in days:
            for at in times:
                hour, minute = map(int, at.split(":"))
                out.append(day.replace(hour=hour, minute=minute, second=0, microsecond=0))
    return out


def _local(utc_iso: str) -> datetime:
    return datetime.fromisoformat(utc_iso).astimezone().replace(tzinfo=None)


def schedule(session: Session, now: datetime) -> None:
    """Buat putaran untuk jadwal yang jatuh tempo; UNIQUE menjaga satu jadwal satu putaran."""
    row = session.get(Setting, "automation")
    if row is None or not row.value.get("enabled"):
        return
    slot = latest_slot(now, row.value["days"], row.value["times"])
    # Jadwal sebelum pengaturan terakhir disimpan bukan jadwal yang terlewat.
    if slot is None or slot <= _local(row.updated_at):
        return
    key = slot.strftime("%Y-%m-%dT%H:%M")
    if session.scalar(select(AutomationRun.id).where(AutomationRun.scheduled_for == key)):
        return
    session.add(AutomationRun(trigger="schedule", scheduled_for=key))
    try:
        session.commit()
    except IntegrityError:
        session.rollback()


# ---------- langkah ----------

def _options(session: Session) -> dict[str, Any]:
    return app_settings.get(session, "automation")


def _script(session: Session, run: AutomationRun) -> Script:
    script = session.get(Script, run.script_id) if run.script_id else None
    if script is None:
        raise StepFailed(MSG_SCRIPT_GONE, final=True)
    return script


def problems(session: Session) -> list[str]:
    """Yang membuat putaran pasti gagal, dicek sebelum ada token atau waktu terpakai."""
    found = [p for platform in _options(session)["platforms"]
             if (p := script_uploads.account_problem(session, platform))]
    if not hyperframes.available():
        found.append(hyperframes.MSG_MISSING)
    bind = session.get_bind()
    for check, error in ((get_script_writer, ScriptWriterUnavailable),
                         (get_scene_animator, AnimatorUnavailable),
                         (script_video.get_speaker, SpeakerUnavailable)):
        try:
            check(bind)
        except error as exc:
            found.append(str(exc))
    return list(dict.fromkeys(found))


def _idea(session: Session, run: AutomationRun) -> bool:
    if found := problems(session):
        raise StepFailed(" ".join(found), final=True)
    options = _options(session)
    if run.script_id is None:
        script = session.scalars(select(Script).where(
            Script.status == "idea", Script.writing_since.is_(None),
            Script.id.not_in(select(AutomationRun.script_id).where(
                AutomationRun.script_id.is_not(None)))).order_by(Script.id)).first()
        if script is None:
            if not options["theme"]:
                raise StepFailed(MSG_NO_IDEA, final=True)
            titles = session.scalars(select(Script.title).where(Script.title != "")
                                     .order_by(Script.id.desc()).limit(40))
            avoid = "; ".join(titles)
            script = Script(
                topic=f"Topik dari tema: {options['theme']}",
                notes=("Pilih sendiri satu topik yang spesifik dan menarik dari tema itu."
                       + (f" Jangan mengulang topik ini: {avoid}" if avoid else ""))[:1000],
                language=options["language"], target_seconds=options["target_seconds"])
            session.add(script)
            session.flush()
            run.topic_from_theme = 1
        script.palette = options["palette"]
        run.script_id = script.id
        session.commit()
    return True


def _write(session: Session, run: AutomationRun) -> bool:
    script = _script(session, run)
    if script.status == "approved":
        return True
    if script.status != "review":
        scripts.write(session, script.id)
        session.expire_all()
        script = _script(session, run)
        if run.topic_from_theme and script.title:
            script.topic, script.notes = script.title, ""
    # Fakta yang diragukan AI diganti versi amannya, karena tidak ada yang mengecek di sini.
    script.scenes = [{**s, "narration": s["suggestion"] or s["narration"], "resolved": True}
                     if s["check"] and not s["resolved"] else s for s in script.scenes]
    session.commit()
    scripts.set_status(session, script.id, "approved")
    return True


def _job(session: Session, run: AutomationRun, job_type: str, done: bool, start: Any) -> bool:
    """Satu langkah Job: True bila hasilnya sudah ada; kalau belum, mulai atau tunggu Job-nya."""
    if done:
        return True
    job = session.get(Job, run.job_id) if run.job_id else None
    if job is not None and job.job_type == job_type:
        if job.status in ("queued", "running"):
            return False
        if job.status == "cancelled":
            raise StepFailed(MSG_JOB_CANCELLED, final=True)
        run.job_id = None
        session.commit()
        if job.status == "failed":
            raise StepFailed(job.error_message or "Langkah ini gagal.")
    run.job_id = start().id
    session.commit()
    return False


def _voice(session: Session, run: AutomationRun) -> bool:
    script = _script(session, run)
    return _job(session, run, "voice_script", script_video.timeline(session, script) is not None,
                lambda: script_video.start_voice(session, script.id))


def _animate(session: Session, run: AutomationRun) -> bool:
    script = _script(session, run)
    return _job(session, run, "animate_script",
                all(script_video.scene_visuals(session, script)),
                lambda: script_video.start_animate(session, script.id, None, ""))


def _is_rendered(session: Session, script: Script) -> bool:
    return (script_video.output_file(script, "output_video_path") is not None
            and script.render_key == script_video.render_key(session, script))


def _render(session: Session, run: AutomationRun) -> bool:
    script = _script(session, run)
    return _job(session, run, "render_script", _is_rendered(session, script),
                lambda: script_video.start_render(session, script.id))


def _approve(session: Session, run: AutomationRun) -> bool:
    if run.approved_at or not _options(session)["require_approval"]:
        return True
    run.status = "waiting"
    session.commit()
    return False


def _upload(session: Session, run: AutomationRun) -> bool:
    script = _script(session, run)
    options = _options(session)
    sent = script_uploads.latest(session, script.id)
    wanted = options["platforms"]
    if any(p in sent and sent[p].mode == "auto" and sent[p].status in ("pending", "uploading")
           for p in wanted):
        return False
    failed = [p for p in wanted if p in sent and sent[p].status == "failed"]
    if failed and run.upload_round == run.attempts + 1:  # ronde ini sudah dikirim dan gagal
        messages = [sent[p].error_message or "Unggahan gagal." for p in failed]
        raise StepFailed(" ".join(messages), final=jobs.CANCELLED_MESSAGE in messages)
    if all(p in sent and script_uploads.is_done(sent[p]) for p in wanted):
        return True
    script_uploads.send(session, script.id, wanted, {"youtube": options["youtube_visibility"]})
    run.upload_round = run.attempts + 1
    session.commit()
    return False


HANDLERS = {"idea": _idea, "script": _write, "voice": _voice, "animate": _animate,
            "render": _render, "approve": _approve, "upload": _upload}


def advance(session: Session, run: AutomationRun) -> None:
    """Majukan satu langkah. Gagal pertama dicoba lagi, gagal kedua menghentikan putaran."""
    run_id, step = run.id, run.step
    try:
        finished = HANDLERS[step](session, run)
    except (StepFailed, ApiError) as exc:
        session.rollback()
        _fail(session, run_id, step, str(exc), final=getattr(exc, "final", False))
        return
    except Exception:  # satu putaran rusak tidak boleh menghentikan jadwal
        session.rollback()
        log.exception("langkah alur otomatis gagal", run_id=run_id, step=step)
        _fail(session, run_id, step, "Terjadi kesalahan di Klipin. Detail ada di log.", final=True)
        return
    if not finished:
        return
    session.expire_all()
    current = session.get(AutomationRun, run_id)
    if current is None or current.status != "running" or current.step != step:
        return  # dibatalkan saat langkahnya berjalan
    current.step = STEPS[STEPS.index(step) + 1]
    current.attempts, current.job_id, current.error_message = 0, None, None
    if current.step == "done":
        current.status = "succeeded"
    session.commit()


def _fail(session: Session, run_id: int, step: str, message: str, *, final: bool) -> None:
    run = session.get(AutomationRun, run_id)
    if run is None or run.status != "running":
        return
    run.attempts += 1
    run.error_message = message[:1000]
    if final or run.attempts >= MAX_ATTEMPTS:
        run.status = "failed"
    log.warning("langkah alur otomatis gagal", run_id=run_id, step=step, attempt=run.attempts,
                status=run.status, detail=message)
    session.commit()


def tick(engine: Engine, now: datetime | None = None) -> None:
    """Satu putaran kerja: jadwal jatuh tempo, lalu satu langkah putaran yang aktif."""
    with Session(engine) as session:
        schedule(session, now or datetime.now())
        run = session.scalars(select(AutomationRun).where(AutomationRun.status == "running")
                              .order_by(AutomationRun.id)).first()
        if run is None:
            run = session.scalars(select(AutomationRun).where(AutomationRun.status == "queued")
                                  .order_by(AutomationRun.id)).first()
            if run is None:
                return
            run.status = "running"
            session.commit()
        advance(session, run)


def loop(engine: Engine, stop: threading.Event) -> None:
    """Thread di Worker. Menulis naskah menunggu LLM, jadi tidak boleh di loop utama Worker."""
    while not stop.wait(TICK_S):
        try:
            tick(engine)
        except Exception:  # mis. database terkunci; dicoba lagi di putaran berikutnya
            log.exception("pengatur alur otomatis gagal")


# ---------- dipanggil API ----------

def _get(session: Session, run_id: int) -> AutomationRun:
    run = session.get(AutomationRun, run_id)
    if run is None:
        raise ApiError(404, "NOT_FOUND", "Putaran tidak ditemukan.")
    return run


def start(session: Session) -> AutomationRun:
    if session.scalar(select(AutomationRun.id).where(
            AutomationRun.status.in_(("queued", "running")))):
        raise ApiError(409, "INVALID_STATE", "Masih ada putaran yang berjalan. Tunggu sampai selesai.")
    if found := problems(session):
        raise ApiError(409, "INVALID_STATE", " ".join(found))
    run = AutomationRun(trigger="manual")
    session.add(run)
    session.commit()
    return run


def _change(session: Session, run_id: int, allowed: tuple[str, ...], message: str,
            **values: Any) -> AutomationRun:
    """Ubah status hanya dari status yang diizinkan; klik kedua mendapat 409."""
    _get(session, run_id)
    changed = session.query(AutomationRun).where(
        AutomationRun.id == run_id, AutomationRun.status.in_(allowed)).update(
        {**values, "updated_at": utcnow()}, synchronize_session=False)
    session.commit()
    if not changed:
        raise ApiError(409, "INVALID_STATE", message)
    session.expire_all()
    return _get(session, run_id)


def approve(session: Session, run_id: int) -> AutomationRun:
    """Setujui unggahan. Ditolak bila videonya berubah sejak ditonton dan belum dirender ulang."""
    script = _script_or_409(session, _get(session, run_id))
    if not _is_rendered(session, script):
        raise ApiError(409, "INVALID_STATE", "Videonya berubah sejak dirender. Render ulang dulu di "
                       "Buat video, lalu setujui.")
    return _change(session, run_id, ("waiting",), "Putaran ini tidak sedang menunggu persetujuan.",
                   status="queued", step="upload", approved_at=utcnow(), attempts=0, upload_round=0)


def _script_or_409(session: Session, run: AutomationRun) -> Script:
    script = session.get(Script, run.script_id) if run.script_id else None
    if script is None:
        raise ApiError(409, "INVALID_STATE", MSG_SCRIPT_GONE)
    return script


def resume(session: Session, run_id: int) -> AutomationRun:
    return _change(session, run_id, ("failed",), "Hanya putaran yang gagal yang bisa dilanjutkan.",
                   status="queued", attempts=0, job_id=None, error_message=None, upload_round=0)


def cancel(session: Session, run_id: int) -> AutomationRun:
    """Hentikan putaran beserta Job-nya. Naskah dan video yang sudah jadi tetap ada."""
    run = _change(session, run_id, ACTIVE, "Putaran ini sudah selesai.", status="cancelled")
    uploads = [u.id for u in script_uploads.latest(session, run.script_id).values()] if run.script_id else []
    for job_id in session.scalars(select(Job.id).where(
            (Job.id == run.job_id) | Job.upload_id.in_(uploads),
            Job.status.in_(("queued", "running")))).all():
        jobs.cancel_job(session, job_id)
    script = session.get(Script, run.script_id) if run.script_id else None
    if run.topic_from_theme and script is not None and script.status == "idea" \
            and script.writing_since is None:
        session.delete(script)  # belum sempat ditulis, jadi bukan ide buatan Pengguna
        session.commit()
    return _get(session, run_id)


def _serialize(session: Session, run: AutomationRun) -> dict[str, Any]:
    script = session.get(Script, run.script_id) if run.script_id else None
    job = session.get(Job, run.job_id) if run.job_id else None
    video = script_video.output_file(script, "output_video_path") if script else None
    return {
        **{k: getattr(run, k) for k in ("id", "trigger", "scheduled_for", "step", "status",
                                        "error_message", "created_at", "updated_at")},
        "script": {"id": script.id, "title": script.title or script.topic,
                   "scenes": len(script.scenes),
                   "output": ({"rendered_at": script.rendered_at,
                               "duration_ms": script.output_duration_ms} if video else None),
                   } if script else None,
        "job": ({"progress_pct": job.progress_pct, "stage": job.stage, "status": job.status}
                if job is not None and job.status in ("queued", "running") else None),
        "uploads": script_uploads.serialize(session, script.id) if script else [],
    }


def overview(session: Session) -> dict[str, Any]:
    options = _options(session)
    upcoming = next_slot(datetime.now(), options["days"], options["times"]) if options["enabled"] else None
    runs = session.scalars(select(AutomationRun).order_by(AutomationRun.id.desc()).limit(HISTORY))
    return {
        "settings": options, "problems": problems(session),
        "next_run": upcoming.strftime("%Y-%m-%dT%H:%M") if upcoming else None,
        "ideas": len(session.scalars(select(Script.id).where(Script.status == "idea")).all()),
        "runs": [_serialize(session, r) for r in runs],
    }
