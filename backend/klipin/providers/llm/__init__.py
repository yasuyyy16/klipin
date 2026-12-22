"""Pemilihan penilai highlight & penilaian paralel (ADR-003, INT-05).

Urutan: API key LLM wajib (tanpa key → `JudgeUnavailable`, skor parsial); `KLIPIN_PROVIDERS=fake`
→ `FakeJudge`; selain itu penyedia dari Pengaturan `llm_provider` (env hanya cadangan) dengan
model dari `llm_models.judge_highlight`.
"""

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import Engine

from klipin import app_settings, secrets
from klipin.config import get_config
from klipin.providers.llm.base import (
    MSG_ANIMATE_NO_MODEL,
    MSG_CAPTION_NO_KEY,
    MSG_CAPTION_NO_MODEL,
    MSG_CHECK_NO_MODEL,
    MSG_NO_KEY,
    MSG_NO_MODEL,
    MSG_SCRIPT_NO_KEY,
    MSG_SCRIPT_NO_MODEL,
    MSG_TRANSLATE_NO_KEY,
    MSG_TRANSLATE_NO_MODEL,
    AnimationInput,
    AnimationSource,
    AnimatorError,
    AnimatorUnavailable,
    CaptionInput,
    CaptionWriter,
    CaptionWriterError,
    CaptionWriterUnavailable,
    HighlightJudge,
    Judgement,
    JudgeResult,
    JudgeUnavailable,
    PlatformCaptionDraft,
    PlatformLimit,
    SceneAnimator,
    SceneDraft,
    ScriptDraft,
    ScriptInput,
    ScriptWriter,
    ScriptWriterError,
    ScriptWriterUnavailable,
    SubtitleChecker,
    SubtitleCheckError,
    SubtitleCheckerUnavailable,
    SubtitleCheckInput,
    TranslateInput,
    TranslateLineInput,
    TranslationError,
    Translator,
    TranslatorUnavailable,
    WindowInput,
    WordFix,
)
from klipin.providers.llm.fake import (
    FakeCaptionWriter,
    FakeJudge,
    FakeSceneAnimator,
    FakeScriptWriter,
    FakeSubtitleChecker,
    FakeTranslator,
)

__all__ = [
    "AnimationInput",
    "AnimationSource",
    "AnimatorError",
    "AnimatorUnavailable",
    "CaptionInput",
    "CaptionWriter",
    "CaptionWriterError",
    "CaptionWriterUnavailable",
    "FakeCaptionWriter",
    "FakeJudge",
    "FakeScriptWriter",
    "FakeSubtitleChecker",
    "FakeTranslator",
    "HighlightJudge",
    "JudgeResult",
    "JudgeUnavailable",
    "Judgement",
    "PlatformCaptionDraft",
    "PlatformLimit",
    "SceneAnimator",
    "SceneDraft",
    "ScriptDraft",
    "ScriptInput",
    "ScriptWriter",
    "ScriptWriterError",
    "ScriptWriterUnavailable",
    "SubtitleCheckError",
    "SubtitleCheckInput",
    "SubtitleChecker",
    "SubtitleCheckerUnavailable",
    "TranslateInput",
    "TranslateLineInput",
    "TranslationError",
    "Translator",
    "TranslatorUnavailable",
    "WindowInput",
    "WordFix",
    "get_caption_writer",
    "get_judge",
    "get_scene_animator",
    "get_script_writer",
    "get_subtitle_checker",
    "get_translator",
    "judge_all",
]

SECRET = "llm_api_key"
PARALLEL = 4  # INT-05
MSG_NO_BASE_URL = "URL endpoint LLM (Base URL) belum diisi di Pengaturan."


def _resolve_llm_config(engine: Engine) -> tuple[str, dict, str | None]:
    cfg = get_config()
    with engine.connect() as conn:
        provider = app_settings.value(conn, "llm_provider") or cfg.klipin_llm_provider
        models = app_settings.value(conn, "llm_models") or {}
        base_url = app_settings.value(conn, "llm_base_url") or cfg.klipin_llm_base_url
    return provider, models or {}, base_url


def get_judge(engine: Engine) -> HighlightJudge:
    key = secrets.get_secret(SECRET)
    if not key:
        raise JudgeUnavailable(MSG_NO_KEY)
    if get_config().klipin_providers == "fake":
        return FakeJudge()
    provider, models, base_url = _resolve_llm_config(engine)
    model = models.get("judge_highlight")
    if not model:
        raise JudgeUnavailable(MSG_NO_MODEL)
    if provider == "anthropic":
        from klipin.providers.llm.anthropic_judge import AnthropicJudge

        return AnthropicJudge(key, model)
    if provider == "gemini":
        from klipin.providers.llm.gemini import GeminiJudge

        return GeminiJudge(key, model)
    if provider == "openai_compat":
        from klipin.providers.llm.openai_compat import OpenAICompatJudge

        if not base_url:
            raise JudgeUnavailable(MSG_NO_BASE_URL)
        return OpenAICompatJudge(key, model, base_url)
    raise JudgeUnavailable(f"Penyedia LLM {provider} belum tersedia di versi ini.")


def get_translator(engine: Engine) -> Translator:
    """Pilih adapter terjemahan dari `llm_provider` dan `llm_models.translate_lines`."""
    key = secrets.get_secret(SECRET)
    if not key:
        raise TranslatorUnavailable(MSG_TRANSLATE_NO_KEY)
    if get_config().klipin_providers == "fake":
        return FakeTranslator()
    provider, models, base_url = _resolve_llm_config(engine)
    model = models.get("translate_lines")
    if not model:
        raise TranslatorUnavailable(MSG_TRANSLATE_NO_MODEL)
    if provider == "anthropic":
        from klipin.providers.llm.anthropic_translate import AnthropicTranslator

        return AnthropicTranslator(key, model)
    if provider == "gemini":
        from klipin.providers.llm.gemini import GeminiTranslator

        return GeminiTranslator(key, model)
    if provider == "openai_compat":
        from klipin.providers.llm.openai_compat import OpenAICompatTranslator

        if not base_url:
            raise TranslatorUnavailable(MSG_NO_BASE_URL)
        return OpenAICompatTranslator(key, model, base_url)
    raise TranslatorUnavailable(f"Penyedia LLM {provider} belum tersedia di versi ini.")


def get_subtitle_checker(engine: Engine) -> SubtitleChecker:
    """Pilih adapter pengecek subtitle; modelnya sama dengan terjemahan (`translate_lines`, K-108)."""
    key = secrets.get_secret(SECRET)
    if not key:
        raise SubtitleCheckerUnavailable(MSG_TRANSLATE_NO_KEY)
    if get_config().klipin_providers == "fake":
        return FakeSubtitleChecker()
    provider, models, base_url = _resolve_llm_config(engine)
    model = models.get("translate_lines")
    if not model:
        raise SubtitleCheckerUnavailable(MSG_CHECK_NO_MODEL)
    if provider == "anthropic":
        from klipin.providers.llm.anthropic_script import AnthropicSubtitleChecker

        return AnthropicSubtitleChecker(key, model)
    if provider == "gemini":
        from klipin.providers.llm.gemini import GeminiSubtitleChecker

        return GeminiSubtitleChecker(key, model)
    if provider == "openai_compat":
        from klipin.providers.llm.openai_compat import OpenAICompatSubtitleChecker

        if not base_url:
            raise SubtitleCheckerUnavailable(MSG_NO_BASE_URL)
        return OpenAICompatSubtitleChecker(key, model, base_url)
    raise SubtitleCheckerUnavailable(f"Penyedia LLM {provider} belum tersedia di versi ini.")


def get_caption_writer(engine: Engine) -> CaptionWriter:
    """Pilih adapter penulis caption dari `llm_provider` dan `llm_models.write_captions`."""
    key = secrets.get_secret(SECRET)
    if not key:
        raise CaptionWriterUnavailable(MSG_CAPTION_NO_KEY)
    if get_config().klipin_providers == "fake":
        return FakeCaptionWriter()
    provider, models, base_url = _resolve_llm_config(engine)
    model = models.get("write_captions")
    if not model:
        raise CaptionWriterUnavailable(MSG_CAPTION_NO_MODEL)
    if provider == "anthropic":
        from klipin.providers.llm.anthropic_captions import AnthropicCaptionWriter

        return AnthropicCaptionWriter(key, model)
    if provider == "gemini":
        from klipin.providers.llm.gemini import GeminiCaptionWriter

        return GeminiCaptionWriter(key, model)
    if provider == "openai_compat":
        from klipin.providers.llm.openai_compat import OpenAICompatCaptionWriter

        if not base_url:
            raise CaptionWriterUnavailable(MSG_NO_BASE_URL)
        return OpenAICompatCaptionWriter(key, model, base_url)
    raise CaptionWriterUnavailable(f"Penyedia LLM {provider} belum tersedia di versi ini.")


def get_script_writer(engine: Engine) -> ScriptWriter:
    """Pilih adapter penulis naskah dari `llm_provider` dan `llm_models.write_script`."""
    key = secrets.get_secret(SECRET)
    if not key:
        raise ScriptWriterUnavailable(MSG_SCRIPT_NO_KEY)
    if get_config().klipin_providers == "fake":
        return FakeScriptWriter()
    provider, models, base_url = _resolve_llm_config(engine)
    model = models.get("write_script")
    if not model:
        raise ScriptWriterUnavailable(MSG_SCRIPT_NO_MODEL)
    if provider == "anthropic":
        from klipin.providers.llm.anthropic_script import AnthropicScriptWriter

        return AnthropicScriptWriter(key, model)
    if provider == "gemini":
        from klipin.providers.llm.gemini import GeminiScriptWriter

        return GeminiScriptWriter(key, model)
    if provider == "openai_compat":
        from klipin.providers.llm.openai_compat import OpenAICompatScriptWriter

        if not base_url:
            raise ScriptWriterUnavailable(MSG_NO_BASE_URL)
        return OpenAICompatScriptWriter(key, model, base_url)
    raise ScriptWriterUnavailable(f"Penyedia LLM {provider} belum tersedia di versi ini.")


def get_scene_animator(engine: Engine) -> SceneAnimator:
    """Pilih adapter animasi dari `llm_provider` dan `llm_models.animate_scene` (K-100)."""
    key = secrets.get_secret(SECRET)
    if not key:
        raise AnimatorUnavailable(MSG_SCRIPT_NO_KEY)
    if get_config().klipin_providers == "fake":
        return FakeSceneAnimator()
    provider, models, base_url = _resolve_llm_config(engine)
    model = models.get("animate_scene")
    if not model:
        raise AnimatorUnavailable(MSG_ANIMATE_NO_MODEL)
    if provider == "anthropic":
        from klipin.providers.llm.anthropic_script import AnthropicSceneAnimator

        return AnthropicSceneAnimator(key, model)
    if provider == "gemini":
        from klipin.providers.llm.gemini import GeminiSceneAnimator

        return GeminiSceneAnimator(key, model)
    if provider == "openai_compat":
        from klipin.providers.llm.openai_compat import OpenAICompatSceneAnimator

        if not base_url:
            raise AnimatorUnavailable(MSG_NO_BASE_URL)
        return OpenAICompatSceneAnimator(key, model, base_url)
    raise AnimatorUnavailable(f"Penyedia LLM {provider} belum tersedia di versi ini.")


def judge_all(judge: HighlightJudge, windows: Sequence[WindowInput], *,
              should_cancel: Callable[[], bool] | None = None,
              on_result: Callable[[WindowInput, JudgeResult], None] | None = None,
              parallel: int | None = None) -> dict[int, JudgeResult]:
    """Nilai semua jendela, maks. `parallel` permintaan sekaligus. `JudgeUnavailable` dan
    `JobCancelled` dari satu jendela diteruskan ke pemanggil (sisa antrean dibatalkan)."""
    workers = parallel if parallel is not None else getattr(judge, "max_parallel", PARALLEL)
    results: dict[int, JudgeResult] = {}
    with ThreadPoolExecutor(max_workers=workers, thread_name_prefix="judge") as pool:
        futures = {pool.submit(judge.judge, w, should_cancel=should_cancel): w for w in windows}
        try:
            for future, window in futures.items():
                result = future.result()
                results[window.key] = result
                if on_result:
                    on_result(window, result)
        except BaseException:
            for f in futures:
                f.cancel()
            raise
    return results
