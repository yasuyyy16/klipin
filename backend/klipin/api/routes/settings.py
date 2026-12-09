from typing import Literal

from fastapi import APIRouter, Query
from sqlalchemy import select, text

from klipin import app_settings, secrets, usage
from klipin.api.deps import DbSession
from klipin.api.errors import ApiError
from klipin.api.schemas.settings import SettingsPatchRequest
from klipin.config import get_config
from klipin.db.models import Setting, SubtitleStyle, utcnow
from klipin.providers.connection import list_llm_models

router = APIRouter(prefix="/api/v1/settings", tags=["settings"])
# Kunci yang boleh JSON null: confirm_usage_over_min null = konfirmasi pemakaian mati (FR-022);
# score_llm_min null = ambang Skor LLM mati (BR-006, keputusan #83).
NULLABLE = {"confirm_usage_over_min", "llm_base_url", "score_llm_min"}


@router.get("")
def get_settings(db: DbSession) -> dict:
    data = app_settings.load_all(db)
    data.setdefault("llm_base_url", None)
    data.setdefault("transcribe_mode", "candidates")
    data.setdefault("score_llm_min", 50)
    data.setdefault("queue_paused", False)
    data["output_dir"] = str(app_settings.output_dir(get_config().klipin_home, data["output_dir"]))
    data["secrets"] = secrets.summary()
    data["storage"] = {"keyring_available": secrets.keyring_available()}
    data["pricing_links"] = usage.PRICING_LINKS  # tautan halaman harga resmi (FR-022)
    return data


@router.patch("")
def patch_settings(body: SettingsPatchRequest, db: DbSession) -> dict:
    changes = body.model_dump(exclude_unset=True)
    nulls = {k: "Wajib diisi." for k, v in changes.items() if v is None and k not in NULLABLE}
    if nulls:
        raise ApiError(400, "VALIDATION_ERROR", "Input tidak valid.", nulls)
    style = changes.get("default_subtitle_style")
    if style is not None and db.scalar(
            select(SubtitleStyle.id).where(SubtitleStyle.name == style)) is None:
        raise ApiError(400, "VALIDATION_ERROR", "Gaya Subtitle tidak ditemukan.",
                       {"default_subtitle_style": "Gaya Subtitle tidak ditemukan."})
    for key, value in changes.items():
        if value is None:  # JSON null (kolom value NOT NULL, jadi bukan NULL SQL)
            db.execute(
                text(
                    "INSERT OR REPLACE INTO settings (key, value, updated_at) "
                    "VALUES (:k, 'null', :now)"
                ),
                {"k": key, "now": utcnow()},
            )
            continue
        row = db.get(Setting, key)
        if row is None:  # kunci seed hilang (DB lama): buat ulang
            db.add(Setting(key=key, value=value))
        else:
            row.value = value
    db.commit()
    return get_settings(db)


@router.get("/llm-models")
def get_llm_models(
    db: DbSession,
    provider: Literal["anthropic", "gemini", "openai_compat"] | None = None,
    base_url: str | None = Query(default=None, max_length=512),
) -> dict:
    eff_provider = provider or app_settings.get(db, "llm_provider") or "anthropic"
    if base_url is not None:
        eff_base_url = base_url.strip() or None
    else:
        eff_base_url = app_settings.get(db, "llm_base_url") or get_config().klipin_llm_base_url
    api_key = secrets.get_secret("llm_api_key") or ""
    return list_llm_models(eff_provider, api_key, base_url=eff_base_url)
