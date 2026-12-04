"""설정(.env)에 따라 1차 번역·2차 검증 단계를 만든다.

두 단계 모두 anthropic(Claude) | openai(ChatGPT) | gemini 중에서 고른다.
- 서비스: TRANSLATE_PROVIDER / PROOFREAD_PROVIDER (비우면 번역 openai, 검증 anthropic)
- 키:     TRANSLATE_API_KEY / PROOFREAD_API_KEY (고른 서비스의 키)
- 모델:   TRANSLATE_MODEL / PROOFREAD_MODEL (비우면 서비스의 기본 모델, common.config.DEFAULT_MODELS)
키가 없으면 ConfigError가 나고, 메시지에 어떤 항목을 채워야 하는지 나온다.
서비스를 추가하려면 chat_backends.py에 어댑터를 더하고, 아래 표와 DEFAULT_MODELS에 한 줄씩 추가한다.
"""
from common.config import Settings, get_settings, require

from .base import TranslateError
from .chat_backends import AnthropicChat, OpenAICompatChat
from .proofread_step import Proofreader
from .translate_step import Translator

# common.config.PROVIDERS(DEFAULT_MODELS)와 같은 서비스 목록을 유지한다 (tests/test_translation_providers.py가 확인)
BACKENDS = {"anthropic": AnthropicChat.create, "openai": OpenAICompatChat.openai, "gemini": OpenAICompatChat.gemini}


def _build(setting: str, provider: str):
    build = BACKENDS.get(provider)
    if not build:
        raise TranslateError("setup", f"{setting}는 {', '.join(BACKENDS)} 중 하나여야 합니다. (현재 값: {provider!r})")
    return build


def make_translator(settings: Settings | None = None) -> Translator:
    s = settings or get_settings()
    build = _build("TRANSLATE_PROVIDER", s.translate_provider)
    require("TRANSLATE_API_KEY", settings=s)
    return Translator(build(s.translate_key, s.translate_model_name))


def make_proofreader(settings: Settings | None = None) -> Proofreader:
    s = settings or get_settings()
    build = _build("PROOFREAD_PROVIDER", s.proofread_provider)
    require("PROOFREAD_API_KEY", settings=s)
    return Proofreader(build(s.proofread_key, s.proofread_model_name))
