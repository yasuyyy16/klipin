"""Job `upload` (FR-020): unggah satu Unggahan `auto` lewat adapter `Publisher` platformnya.

Error jaringan/5xx/429 dicoba ulang sampai 3 percobaan (`uploads.attempts`); error otorisasi →
Akun Unggah `needs_reauth`. Gagal/batal → `pipeline.on_failed` menandai Unggahan `failed`.
"""

from dataclasses import replace
from time import sleep
from typing import Any

from sqlalchemy import text
from sqlalchemy.orm import Session

from klipin import app_settings
from klipin.config import get_config
from klipin.db.models import Clip, LayoutPreset, Script, Upload, UploadAccount, utcnow
from klipin.publishing import manual, registry, tokens
from klipin.publishing.base import (
    PublisherAuthError,
    PublisherError,
    PublisherTransientError,
    PublishHooks,
    PublishRequest,
    PublishResult,
)
from klipin.worker.context import JobContext
from klipin.worker.handlers import register

MAX_ATTEMPTS = 3
BACKOFF_S = (2, 4)
STATE_COLUMNS = ("platform_publish_id", "resumable_session_url")
MSG_REAUTH = "Koneksi {platform} kedaluwarsa. Hubungkan ulang di Pengaturan."
MSG_GAVE_UP = "Gagal mengunggah ke {platform} setelah 3 percobaan."
MSG_NO_FILE = "File hasil render tidak ditemukan. Render ulang klip."


def _update_upload(ctx: JobContext, **cols: Any) -> None:
    sets = ", ".join(f"{k} = :{k}" for k in cols)
    with ctx.engine.begin() as conn:
        conn.execute(text(f"UPDATE uploads SET {sets}, updated_at = :now WHERE id = :id"),
                     {**cols, "now": utcnow(), "id": ctx.upload_id})


def _mark_needs_reauth(ctx: JobContext, account_id: int, detail: str) -> None:
    with ctx.engine.begin() as conn:
        conn.execute(text("UPDATE upload_accounts SET account_status = 'needs_reauth', "
                          "last_error = :err WHERE id = :id AND account_status = 'connected'"),
                     {"err": detail[:500], "id": account_id})


def _prepare(ctx: JobContext) -> tuple[Upload, UploadAccount, PublishRequest] | None:
    with Session(ctx.engine) as session:
        upload = session.get(Upload, ctx.upload_id)
        if upload is None or upload.mode != "auto" or upload.status not in ("pending", "uploading"):
            ctx.log("Unggahan tidak lagi menunggu diunggah, Job dilewati.")
            return None
        account = session.get(UploadAccount, upload.upload_account_id)
        if upload.script_id is not None:  # video faceless (K-101)
            clip: Clip | Script | None = session.get(Script, upload.script_id)
        else:
            clip = session.get(Clip, upload.clip_id)
        file_bytes = manual._file_bytes(clip) if clip else None
        if account is None or clip is None or file_bytes is None:
            raise RuntimeError(MSG_NO_FILE)
        templates = app_settings.load_all(session).get("caption_templates") or {}
        hashtags = list(upload.hashtags or [])
        if isinstance(clip, Script):
            channel, layout = account.display_name, "faceless"
        else:
            channel = manual._channel_name(session, clip.source_stream_id)
            preset = session.get(LayoutPreset, clip.layout_preset_id)
            layout = preset.code if preset else None
        request = PublishRequest(
            upload_id=upload.id, platform=upload.platform, file_path=str(clip.output_video_path),
            file_bytes=file_bytes, duration_ms=manual.output_duration_ms(clip), title=upload.title,
            caption=upload.caption, hashtags=hashtags,
            description=manual.format_caption_full(upload.caption, hashtags,
                                                   str(templates.get(upload.platform) or ""), channel),
            visibility=upload.visibility, target_id=account.target_id,
            platform_publish_id=upload.platform_publish_id,
            resumable_session_url=upload.resumable_session_url,
            layout_preset=layout)
        session.expunge_all()
        return upload, account, request


def _publish_with_retry(ctx: JobContext, upload: Upload, account: UploadAccount,
                        request: PublishRequest) -> PublishResult:
    label = registry.PLATFORM_NAMES[upload.platform]
    publisher = registry.get_publisher(upload.platform)
    if publisher is None:
        raise RuntimeError(registry.setup_hint(get_config(), upload.platform))
    store = tokens.store(account.keyring_ref)
    if not store.load():
        _mark_needs_reauth(ctx, account.id, "Token tidak ditemukan di keyring.")
        raise RuntimeError(MSG_REAUTH.format(platform=label))

    def save_state(**cols: Any) -> None:
        nonlocal request  # percobaan berikutnya harus tahu publish_id yang sudah dibuat
        cols = {k: v for k, v in cols.items() if k in STATE_COLUMNS}
        request = replace(request, **cols)
        _update_upload(ctx, **cols)

    hooks = PublishHooks(progress=ctx.progress, save_state=save_state,
                         should_cancel=ctx.cancel_event.is_set)
    attempts = upload.attempts
    while True:
        if attempts >= MAX_ATTEMPTS:
            raise RuntimeError(MSG_GAVE_UP.format(platform=label))
        attempts += 1
        _update_upload(ctx, status="uploading", attempts=attempts)
        ctx.progress(0, f"Mengunggah ke {label} (percobaan {attempts}/{MAX_ATTEMPTS})")
        try:
            return publisher.publish(request, store, hooks)
        except PublisherAuthError as exc:
            _mark_needs_reauth(ctx, account.id, str(exc))
            raise RuntimeError(MSG_REAUTH.format(platform=label)) from exc
        except PublisherTransientError as exc:
            ctx.log(f"Percobaan {attempts} gagal sementara: {exc}")
            if attempts < MAX_ATTEMPTS:
                sleep(BACKOFF_S[attempts - 1])
                ctx.check_cancelled()
        except PublisherError as exc:
            if ctx.cancel_event.is_set():  # Unggahan sudah `failed` oleh pembatalan: simpan peringatannya
                _update_upload(ctx, error_message=str(exc))
            raise RuntimeError(str(exc)) from exc


@register("upload")
def run(ctx: JobContext) -> None:
    prepared = _prepare(ctx)
    if prepared is None:
        return
    upload, account, request = prepared
    if upload.external_post_id:  # respons sukses sempat hilang: jangan posting dobel
        _update_upload(ctx, status="uploaded", uploaded_at=utcnow(), resumable_session_url=None)
        return
    result = _publish_with_retry(ctx, upload, account, request)
    if result.draft:  # belum terposting: Pengguna menyelesaikannya, lalu menandai seperti Unggahan manual
        _update_upload(ctx, mode="manual", status="pending", visibility=None, resumable_session_url=None,
                       platform_publish_id=result.external_post_id, error_message=None)
        ctx.log(f"Draf masuk ke Kotak masuk {registry.PLATFORM_NAMES[upload.platform]}.")
        return
    _update_upload(ctx, status="uploaded", external_post_id=result.external_post_id,
                   external_url=result.external_url, posted_as_private=int(result.posted_as_private),
                   uploaded_at=utcnow(), resumable_session_url=None, error_message=None)
    ctx.log(f"Terposting di {registry.PLATFORM_NAMES[upload.platform]}: {result.external_url or '-'}")
