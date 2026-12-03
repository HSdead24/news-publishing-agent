"""설정(TRANSLATE_PROVIDER, PROOFREAD_PROVIDER)에 따라 번역·교정 단계를 만든다.

- 번역: anthropic(Claude, 기본) | gemini
- 교정: openai(ChatGPT, 기본) | gemini
키가 없으면 ConfigError가 나고, 메시지에 어떤 항목을 채워야 하는지 나온다.
서비스를 추가하려면 chat_backends.py에 어댑터를 더하고 아래 표에 한 줄을 추가한다.
"""
from common.config import Settings, get_settings, require

from .base import TranslateError
from .chat_backends import AnthropicChat, OpenAICompatChat
from .proofread_step import Proofreader
from .translate_step import Translator

TRANSLATE_BACKENDS = {"anthropic": AnthropicChat.from_settings, "gemini": OpenAICompatChat.gemini}
PROOFREAD_BACKENDS = {"openai": OpenAICompatChat.openai, "gemini": OpenAICompatChat.gemini}


def make_translator(settings: Settings | None = None) -> Translator:
    s = settings or get_settings()
    build = TRANSLATE_BACKENDS.get(s.translate_provider)
    if not build:
        raise TranslateError("setup", f"TRANSLATE_PROVIDER는 {' 또는 '.join(TRANSLATE_BACKENDS)}이어야 합니다. (현재 값: {s.translate_provider!r})")
    require("TRANSLATE_API_KEY", settings=s)
    return Translator(build(s, api_key=s.translate_key))


def make_proofreader(settings: Settings | None = None) -> Proofreader:
    s = settings or get_settings()
    build = PROOFREAD_BACKENDS.get(s.proofread_provider)
    if not build:
        raise TranslateError("setup", f"PROOFREAD_PROVIDER는 {' 또는 '.join(PROOFREAD_BACKENDS)}이어야 합니다. (현재 값: {s.proofread_provider!r})")
    require("PROOFREAD_API_KEY", settings=s)
    return Proofreader(build(s, api_key=s.proofread_key))
