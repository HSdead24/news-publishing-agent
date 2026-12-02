"""OpenAI 호환 형식으로 호출하는 공통 부분과, 그 형식으로 번역하는 단계.

OpenAI뿐 아니라 Gemini처럼 OpenAI 호환 주소를 제공하는 서비스를 같은 코드로 호출한다.
- 엄격한 JSON 스키마(response_format=json_schema)로 응답 형식을 강제한다.
- 서비스가 그 기능을 지원하지 않으면(요청이 거부되면) 느슨한 JSON 모드로 한 번 다시 시도한다.
"""
import json

from common.config import Settings, get_settings, require
from common.logging import get_logger

from .base import TranslateError, wrap_api_error
from .claude_step import ClaudeTranslator
from .prompts import TRANSLATE_SCHEMA, TRANSLATE_SYSTEM

log = get_logger("translation.compat")

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"


def make_client(api_key: str, base_url: str | None = None):
    try:
        import openai
    except ImportError:
        raise TranslateError("setup", "openai 패키지가 없습니다. `pip install -r requirements.txt`를 실행하세요.")
    return openai.OpenAI(api_key=api_key, base_url=base_url, max_retries=3, timeout=120.0)


def chat_json(client, model: str, messages: list[dict], schema: dict, name: str, label: str) -> dict:
    """모델에 요청해 스키마에 맞는 JSON(dict)을 받는다. 실패는 TranslateError로 바꿔 던진다."""
    strict = {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}}
    try:
        resp = client.chat.completions.create(model=model, messages=messages, response_format=strict)
    except Exception as e:  # noqa: BLE001
        if type(e).__name__ == "BadRequestError" and any(w in str(e).lower() for w in ("response_format", "json_schema", "schema")):
            log.warning("%s가 엄격한 JSON 스키마를 지원하지 않아 느슨한 JSON 모드로 다시 시도합니다.", label)
            loose = messages + [{"role": "user", "content": "Return only a JSON object that follows this JSON schema:\n"
                                 + json.dumps(schema, ensure_ascii=False)}]
            try:
                resp = client.chat.completions.create(model=model, messages=loose, response_format={"type": "json_object"})
            except Exception as e2:  # noqa: BLE001
                raise wrap_api_error(e2, label) from e2
        else:
            raise wrap_api_error(e, label) from e
    choice = resp.choices[0]
    if getattr(choice, "finish_reason", None) == "length":
        raise TranslateError("too_long", "기사가 너무 길어 응답이 중간에 끊겼습니다.")
    if getattr(choice.message, "refusal", None):
        raise TranslateError("bad_output", f"{label}가 요청을 거부했습니다.")
    try:
        data = json.loads(choice.message.content)
    except (TypeError, ValueError):
        raise TranslateError("bad_output", f"{label}가 결과를 정해진 형식으로 돌려주지 않았습니다.")
    return data[0] if isinstance(data, list) and data and isinstance(data[0], dict) else data


class OpenAICompatTranslator(ClaudeTranslator):
    """1차 번역을 OpenAI 호환 서비스(예: Gemini)로 한다. 인터페이스는 ClaudeTranslator와 같다."""

    def __init__(self, client, model: str, label: str = "OpenAI", max_attempts: int = 3):
        self.client, self.model, self.label = client, model, label
        self.max_tokens, self.max_attempts = None, max_attempts

    @classmethod
    def gemini(cls, settings: Settings | None = None) -> "OpenAICompatTranslator":
        s = require("GEMINI_API_KEY", "GEMINI_MODEL", settings=settings or get_settings())
        return cls(make_client(s.gemini_api_key, GEMINI_BASE_URL), s.gemini_model, label="Gemini")

    def _call(self, messages: list[dict]) -> dict:
        msgs = [{"role": "system", "content": TRANSLATE_SYSTEM}] + messages
        return chat_json(self.client, self.model, msgs, TRANSLATE_SCHEMA, "translation_result", self.label)
