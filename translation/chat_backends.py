"""모델 서비스 연결(어댑터). 번역·교정 단계는 서비스를 모르고 `json(system, messages, schema, name)`만 부른다.

서비스를 추가하거나 바꾸려면 이 파일에 같은 모양의 클래스를 더하고 factory.py에 연결하면 된다.
- AnthropicChat   : Claude. 구조화 출력(output_config.format)으로 정해진 JSON 형식을 보장한다.
                    (도구 강제 호출은 Sonnet·Opus 5.5, Fable 5.2가 400으로 거부해 쓰지 않는다.)
- OpenAICompatChat: OpenAI 호환 형식을 쓰는 서비스(OpenAI, Gemini 등). 엄격한 JSON 스키마 응답을 쓰고,
                    서비스가 지원하지 않으면 느슨한 JSON 모드로 한 번 다시 시도한다.
각 어댑터는 label(오류 메시지에 쓰는 서비스 이름)과 model(저장되는 모델 이름)을 가진다.
"""
import json

from common.config import Settings, get_settings, require
from common.logging import get_logger

from .base import TranslateError, wrap_api_error

log = get_logger("translation.backend")

GEMINI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"


# ═══ Claude ═════════════════════════════════════════════════════════════
class AnthropicChat:
    label = "Claude"

    def __init__(self, client, model: str, max_tokens: int = 16000):
        self.client, self.model, self.max_tokens = client, model, max_tokens

    @classmethod
    def from_settings(cls, settings: Settings | None = None, *, api_key: str | None = None) -> "AnthropicChat":
        s = require("CLAUDE_MODEL", settings=settings or get_settings())
        key = api_key if api_key is not None else require("ANTHROPIC_API_KEY", settings=s).anthropic_api_key
        try:
            import anthropic
        except ImportError:
            raise TranslateError("setup", "anthropic 패키지가 없습니다. `pip install -r requirements.txt`를 실행하세요.")
        return cls(anthropic.Anthropic(api_key=key, max_retries=3, timeout=120.0), s.claude_model)

    def json(self, system: str, messages: list[dict], schema: dict, name: str) -> dict:
        try:
            resp = self.client.messages.create(
                model=self.model, max_tokens=self.max_tokens, system=system, messages=messages,
                output_config={"format": {"type": "json_schema", "schema": schema}})
        except Exception as e:  # noqa: BLE001  SDK 예외를 담당자용 설명으로 바꾼다
            raise wrap_api_error(e, self.label) from e
        if getattr(resp, "stop_reason", None) == "max_tokens":
            raise TranslateError("too_long", "기사가 너무 길어 응답이 중간에 끊겼습니다.")
        if getattr(resp, "stop_reason", None) == "refusal":
            raise TranslateError("bad_output", f"{self.label}가 요청을 거부했습니다.")
        # 앞에 추론(thinking) 블록이 올 수 있어 글 블록만 모은다
        text = "".join(b.text for b in resp.content if getattr(b, "type", None) == "text")
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise TranslateError("bad_output", f"{self.label}가 결과를 정해진 형식으로 돌려주지 않았습니다.")
        return data


# ═══ OpenAI 호환 (OpenAI, Gemini 등) ═══════════════════════════════════════
def make_openai_client(api_key: str, base_url: str | None = None):
    try:
        import openai
    except ImportError:
        raise TranslateError("setup", "openai 패키지가 없습니다. `pip install -r requirements.txt`를 실행하세요.")
    return openai.OpenAI(api_key=api_key, base_url=base_url, max_retries=3, timeout=120.0)


class OpenAICompatChat:
    def __init__(self, client, model: str, label: str = "OpenAI"):
        self.client, self.model, self.label = client, model, label

    @classmethod
    def openai(cls, settings: Settings | None = None, *, api_key: str | None = None) -> "OpenAICompatChat":
        s = require("OPENAI_MODEL", settings=settings or get_settings())
        key = api_key if api_key is not None else require("OPENAI_API_KEY", settings=s).openai_api_key
        return cls(make_openai_client(key), s.openai_model, "OpenAI")

    @classmethod
    def gemini(cls, settings: Settings | None = None, *, api_key: str | None = None) -> "OpenAICompatChat":
        s = require("GEMINI_MODEL", settings=settings or get_settings())
        key = api_key if api_key is not None else require("GEMINI_API_KEY", settings=s).gemini_api_key
        return cls(make_openai_client(key, GEMINI_BASE_URL), s.gemini_model, "Gemini")

    def json(self, system: str, messages: list[dict], schema: dict, name: str) -> dict:
        msgs = [{"role": "system", "content": system}] + messages
        strict = {"type": "json_schema", "json_schema": {"name": name, "strict": True, "schema": schema}}
        try:
            resp = self.client.chat.completions.create(model=self.model, messages=msgs, response_format=strict)
        except Exception as e:  # noqa: BLE001
            if type(e).__name__ == "BadRequestError" and any(w in str(e).lower() for w in ("response_format", "json_schema", "schema")):
                log.warning("%s가 엄격한 JSON 스키마를 지원하지 않아 느슨한 JSON 모드로 다시 시도합니다.", self.label)
                loose = msgs + [{"role": "user", "content": "Return only a JSON object that follows this JSON schema:\n"
                                 + json.dumps(schema, ensure_ascii=False)}]
                try:
                    resp = self.client.chat.completions.create(model=self.model, messages=loose,
                                                               response_format={"type": "json_object"})
                except Exception as e2:  # noqa: BLE001
                    raise wrap_api_error(e2, self.label) from e2
            else:
                raise wrap_api_error(e, self.label) from e
        choice = resp.choices[0]
        if getattr(choice, "finish_reason", None) == "length":
            raise TranslateError("too_long", "기사가 너무 길어 응답이 중간에 끊겼습니다.")
        if getattr(choice.message, "refusal", None):
            raise TranslateError("bad_output", f"{self.label}가 요청을 거부했습니다.")
        try:
            data = json.loads(choice.message.content)
        except (TypeError, ValueError):
            raise TranslateError("bad_output", f"{self.label}가 결과를 정해진 형식으로 돌려주지 않았습니다.")
        return data[0] if isinstance(data, list) and data and isinstance(data[0], dict) else data
