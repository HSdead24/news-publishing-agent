"""설정(TRANSLATE_PROVIDER, PROOFREAD_PROVIDER)에 따라 번역·교정 단계를 만든다.

- 번역: anthropic(Claude, 기본) | gemini
- 교정: openai(ChatGPT, 기본) | gemini
키가 없으면 ConfigError가 나고, 메시지에 어떤 항목을 채워야 하는지 나온다.
"""
from common.config import Settings, get_settings

from .base import TranslateError
from .chatgpt_step import GPTProofreader
from .claude_step import ClaudeTranslator
from .openai_compat import OpenAICompatTranslator

TRANSLATE_PROVIDERS = ("anthropic", "gemini")
PROOFREAD_PROVIDERS = ("openai", "gemini")


def make_translator(settings: Settings | None = None):
    s = settings or get_settings()
    if s.translate_provider == "anthropic":
        return ClaudeTranslator.from_settings(s)
    if s.translate_provider == "gemini":
        return OpenAICompatTranslator.gemini(s)
    raise TranslateError("setup", f"TRANSLATE_PROVIDER는 {' 또는 '.join(TRANSLATE_PROVIDERS)}이어야 합니다. (현재 값: {s.translate_provider!r})")


def make_proofreader(settings: Settings | None = None):
    s = settings or get_settings()
    if s.proofread_provider == "openai":
        return GPTProofreader.from_settings(s)
    if s.proofread_provider == "gemini":
        return GPTProofreader.gemini(s)
    raise TranslateError("setup", f"PROOFREAD_PROVIDER는 {' 또는 '.join(PROOFREAD_PROVIDERS)}이어야 합니다. (현재 값: {s.proofread_provider!r})")
