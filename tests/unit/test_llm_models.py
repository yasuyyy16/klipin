"""Unit tests untuk `list_models` pada penyedia LLM (openai_compat, gemini, anthropic)."""

from types import SimpleNamespace

import httpx
import pytest

from klipin.providers.llm import anthropic_judge, gemini, openai_compat


def _mock_client(handler) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler))


def test_openai_compat_list_models_parses_data_and_dedupes():
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.url.path.endswith("/models")
        assert req.headers["authorization"] == "Bearer sk-test"
        return httpx.Response(
            200,
            json={
                "data": [
                    {"id": "OtakUntukIde"},
                    {"id": "OtakUntukIde"},
                    {"id": "gpt-4o-mini", "display_name": "GPT-4o Mini"},
                ]
            },
        )

    models = openai_compat.list_models("sk-test", "http://localhost:20128/v1", client=_mock_client(handler))
    assert models == [
        {"id": "OtakUntukIde", "label": "OtakUntukIde"},
        {"id": "gpt-4o-mini", "label": "GPT-4o Mini"},
    ]


def test_openai_compat_list_models_fallback_and_errors():
    client_models = _mock_client(lambda _: httpx.Response(200, json={"models": ["llama3.1", {"name": "qwen2.5"}]}))
    assert openai_compat.list_models("", "http://localhost:11434/v1", client=client_models) == [
        {"id": "llama3.1", "label": "llama3.1"},
        {"id": "qwen2.5", "label": "qwen2.5"},
    ]

    with pytest.raises(openai_compat.OpenAICompatApiError):
        openai_compat.list_models("", None)

    client_401 = _mock_client(lambda _: httpx.Response(401, json={"error": {"message": "bad token"}}))
    with pytest.raises(openai_compat.OpenAICompatAuthError):
        openai_compat.list_models("bad", "http://localhost:20128/v1", client=client_401)

    def raise_connect(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    with pytest.raises(openai_compat.OpenAICompatApiError):
        openai_compat.list_models("k", "http://localhost:20128/v1", client=_mock_client(raise_connect))


def test_gemini_list_models_filters_generate_content_and_strips_prefix():
    def handler(req: httpx.Request) -> httpx.Response:
        assert req.headers["x-goog-api-key"] == "AIza-test"
        return httpx.Response(
            200,
            json={
                "models": [
                    {
                        "name": "models/gemini-2.5-flash",
                        "displayName": "Gemini 2.5 Flash",
                        "supportedGenerationMethods": ["generateContent", "countTokens"],
                    },
                    {
                        "name": "models/text-embedding-004",
                        "displayName": "Text Embedding",
                        "supportedGenerationMethods": ["embedContent"],
                    },
                ]
            },
        )

    assert gemini.list_models("AIza-test", client=_mock_client(handler)) == [
        {"id": "gemini-2.5-flash", "label": "Gemini 2.5 Flash"},
    ]

    client_403 = _mock_client(lambda _: httpx.Response(403, json={"error": {"message": "denied"}}))
    with pytest.raises(gemini.GeminiAuthError):
        gemini.list_models("bad", client=client_403)


def test_anthropic_list_models():
    class FakeModels:
        def list(self, *, limit: int):
            assert limit == 100
            return SimpleNamespace(
                data=[
                    SimpleNamespace(id="claude-sonnet-4-20250514", display_name="Claude Sonnet 4"),
                    SimpleNamespace(id="claude-sonnet-4-20250514", display_name="Claude Sonnet 4"),
                ]
            )

    fake_client = SimpleNamespace(models=FakeModels())
    assert anthropic_judge.list_models("sk-ant", client=fake_client) == [
        {"id": "claude-sonnet-4-20250514", "label": "Claude Sonnet 4"},
    ]
