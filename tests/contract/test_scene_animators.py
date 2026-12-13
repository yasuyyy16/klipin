"""Kontrak adapter `animate_scene` (K-100): Anthropic, Gemini, OpenAI-compatible, palsu."""

import anthropic
import httpx2
import pytest

from klipin import secrets
from klipin.animation import PALETTES
from klipin.config import get_config
from klipin.providers import llm
from klipin.providers.llm import (
    AnimationInput,
    AnimationSource,
    AnimatorError,
    AnimatorUnavailable,
    anthropic_script,
    gemini,
    openai_compat,
)
from tests.contract import test_anthropic_translate as anthropic_kit
from tests.contract import test_gemini as gemini_kit
from tests.contract import test_openai_compat as compat_kit
from tests.contract.test_script_writers import _anthropic_body

VALID = {"css": "#a{color:red}", "html": '<p id="a">x</p>', "js": 'tl.to("#a",{x:1},0);'}
INPUT = AnimationInput(number=1, narration="Halo.", visual="", duration_s=3.0,
                       colors=PALETTES["navy"][1], script_text="1. Halo.")


def _animators(*answers):
    def bodies(wrap):
        return [(s, wrap(b) if s == 200 else b) for s, b in answers]

    a_srv = anthropic_kit.Server(*bodies(_anthropic_body))
    client = anthropic.Anthropic(
        api_key="sk-uji", max_retries=0,
        http_client=anthropic.DefaultHttpxClient(transport=httpx2.MockTransport(a_srv)))
    g_srv = gemini_kit.MockServer(*bodies(gemini_kit._ok_body))
    c_srv = compat_kit.MockServer(*bodies(compat_kit._chat_ok))
    quiet = {"sleep": lambda _s: None}
    return [
        (anthropic_script.AnthropicSceneAnimator("k", "m", client=client, **quiet), a_srv),
        (gemini.GeminiSceneAnimator("k", "m", client=gemini_kit._client(g_srv), **quiet), g_srv),
        (openai_compat.OpenAICompatSceneAnimator(
            "k", "m", compat_kit.BASE, client=compat_kit._client(c_srv), **quiet), c_srv),
    ]


def test_valid_scene_parsed_by_every_adapter():
    for animator, srv in _animators((200, VALID)):
        assert animator.animate(INPUT) == AnimationSource(**VALID), animator.name
        assert len(srv.requests) == 1


def test_incomplete_answer_retried_once():
    for animator, srv in _animators((200, {"css": "", "html": "", "js": ""}), (200, VALID)):
        assert animator.animate(INPUT) == AnimationSource(**VALID), animator.name
        assert len(srv.requests) == 2


def test_incomplete_twice_fails():
    for animator, srv in _animators((200, {"css": ""})):
        with pytest.raises(AnimatorError) as err:
            animator.animate(INPUT)
        assert err.value.detail and len(srv.requests) == 2, animator.name


def test_rejected_key_not_retried():
    for animator, srv in _animators((401, {"error": {"message": "key salah", "type": "auth"}})):
        with pytest.raises(AnimatorError) as err:
            animator.animate(INPUT)
        assert "401" in err.value.detail and len(srv.requests) == 1, animator.name


def test_factory(engine, home, memory_keyring, monkeypatch):
    with pytest.raises(AnimatorUnavailable):
        llm.get_scene_animator(engine)
    secrets.set_secret("llm_api_key", "sk-uji")
    assert llm.get_scene_animator(engine).name == "fake"
    monkeypatch.setenv("KLIPIN_PROVIDERS", "real")
    get_config.cache_clear()
    with pytest.raises(AnimatorUnavailable, match="animasi"):  # model belum dipilih
        llm.get_scene_animator(engine)
