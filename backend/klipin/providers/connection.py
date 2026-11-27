"""Tes koneksi API key (FR-021). Penyedia asli ditambahkan bersama adapternya."""

import time

from klipin.config import get_config

TIMEOUT_S = 10  # 06-api.md §4


def test_connection(provider: str, value: str, *, base_url: str | None = None) -> dict:
    if get_config().klipin_providers == "fake":
        start = time.perf_counter()
        # Penyedia palsu: key berawalan "invalid" dianggap ditolak, untuk menguji UI gagal.
        if value.startswith("invalid"):
            return {"ok": False, "provider": provider, "error": "401 invalid api key"}
        return {"ok": True, "provider": provider,
                "latency_ms": int((time.perf_counter() - start) * 1000)}
    if provider in ("deepgram", "assemblyai"):
        from klipin.providers.transcriber import TranscriberError, assemblyai, deepgram

        start = time.perf_counter()
        try:
            (deepgram if provider == "deepgram" else assemblyai).test_key(value)
        except TranscriberError as e:
            detail = getattr(e, "detail", "")
            return {"ok": False, "provider": provider,
                    "error": f"{e} ({detail})" if detail else str(e)}
        return {"ok": True, "provider": provider,
                "latency_ms": int((time.perf_counter() - start) * 1000)}
    if provider == "anthropic":
        import anthropic

        from klipin.providers.llm import anthropic_judge

        start = time.perf_counter()
        try:
            anthropic_judge.test_key(value)
        except anthropic.AuthenticationError:
            return {"ok": False, "provider": provider,
                    "error": "API key LLM ditolak penyedia (401)."}
        except anthropic.APIError as e:
            return {"ok": False, "provider": provider,
                    "error": f"Tes koneksi gagal: {type(e).__name__}"}
        return {"ok": True, "provider": provider,
                "latency_ms": int((time.perf_counter() - start) * 1000)}
    if provider == "gemini":
        from klipin.providers.llm import gemini

        start = time.perf_counter()
        try:
            gemini.test_key(value)
        except gemini.GeminiAuthError:
            return {"ok": False, "provider": provider,
                    "error": "API key Gemini tidak valid atau ditolak penyedia."}
        except gemini.GeminiApiError as e:
            return {"ok": False, "provider": provider,
                    "error": f"Tes koneksi gagal: {e}"}
        return {"ok": True, "provider": provider,
                "latency_ms": int((time.perf_counter() - start) * 1000)}
    if provider == "openai_compat":
        from klipin.providers.llm import openai_compat

        start = time.perf_counter()
        try:
            openai_compat.test_key(value, base_url)
        except openai_compat.OpenAICompatAuthError:
            return {"ok": False, "provider": provider,
                    "error": "API key ditolak endpoint LLM (401/403)."}
        except openai_compat.OpenAICompatApiError as e:
            return {"ok": False, "provider": provider,
                    "error": str(e)}
        return {"ok": True, "provider": provider,
                "latency_ms": int((time.perf_counter() - start) * 1000)}
    return {"ok": False, "provider": provider,
            "error": "Tes koneksi untuk penyedia ini belum tersedia di versi ini."}


def list_llm_models(provider: str, value: str, *, base_url: str | None = None) -> dict:
    """Ambil daftar model dari endpoint penyedia LLM aktif tanpa membocorkan API key."""
    if get_config().klipin_providers == "fake":
        if value.startswith("invalid"):
            return {"ok": False, "provider": provider, "models": [], "error": "401 invalid api key"}
        return {
            "ok": True,
            "provider": provider,
            "models": [
                {"id": "fake-fast", "label": "fake-fast"},
                {"id": "fake-smart", "label": "fake-smart"},
            ],
            "error": None,
        }
    if provider == "anthropic":
        if not value.strip():
            return {"ok": False, "provider": provider, "models": [], "error": "API key LLM belum diisi."}
        import anthropic

        from klipin.providers.llm import anthropic_judge

        try:
            models = anthropic_judge.list_models(value)
        except anthropic.AuthenticationError:
            return {"ok": False, "provider": provider, "models": [], "error": "API key LLM ditolak penyedia (401)."}
        except anthropic.APIError as e:
            return {"ok": False, "provider": provider, "models": [],
                    "error": f"Gagal membaca daftar model: {type(e).__name__}"}
        return {"ok": True, "provider": provider, "models": models, "error": None}
    if provider == "gemini":
        if not value.strip():
            return {"ok": False, "provider": provider, "models": [], "error": "API key LLM belum diisi."}
        from klipin.providers.llm import gemini

        try:
            models = gemini.list_models(value)
        except gemini.GeminiAuthError:
            return {"ok": False, "provider": provider, "models": [],
                    "error": "API key Gemini tidak valid atau ditolak penyedia."}
        except gemini.GeminiApiError as e:
            return {"ok": False, "provider": provider, "models": [],
                    "error": f"Gagal membaca daftar model: {e}"}
        return {"ok": True, "provider": provider, "models": models, "error": None}
    if provider == "openai_compat":
        from klipin.providers.llm import openai_compat

        try:
            models = openai_compat.list_models(value, base_url)
        except openai_compat.OpenAICompatAuthError:
            return {"ok": False, "provider": provider, "models": [],
                    "error": "API key ditolak endpoint LLM (401/403)."}
        except openai_compat.OpenAICompatApiError as e:
            return {"ok": False, "provider": provider, "models": [], "error": str(e)}
        return {"ok": True, "provider": provider, "models": models, "error": None}
    return {"ok": False, "provider": provider, "models": [],
            "error": "Daftar model untuk penyedia ini tidak didukung."}
