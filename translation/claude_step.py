"""1차 번역 (Claude). 도구 호출(tool use)로 정해진 JSON 형식을 강제해 받는다."""
from common.config import Settings, get_settings, require
from common.logging import get_logger

from .base import BatchResult, TranslateError, check_segments, parse_flags, wrap_api_error
from .prompts import TRANSLATE_SCHEMA, TRANSLATE_SYSTEM, correction_message, translate_prompt
from .segments import Segment

log = get_logger("translation.claude")

TOOL = {
    "name": "submit_translation",
    "description": "Submit the English translation of the title and all segments.",
    "input_schema": TRANSLATE_SCHEMA,
}


class ClaudeTranslator:
    def __init__(self, client, model: str, max_tokens: int = 16000, max_attempts: int = 3):
        self.client, self.model = client, model
        self.max_tokens, self.max_attempts = max_tokens, max_attempts

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> "ClaudeTranslator":
        s = require("ANTHROPIC_API_KEY", "CLAUDE_MODEL", settings=settings or get_settings())
        try:
            import anthropic
        except ImportError:
            raise TranslateError("setup", "anthropic 패키지가 없습니다. `pip install -r requirements.txt`를 실행하세요.")
        return cls(anthropic.Anthropic(api_key=s.anthropic_api_key, max_retries=3, timeout=120.0), s.claude_model)

    def translate(self, title_ko: str, segments: list[Segment], hints: list[str]) -> BatchResult:
        messages = [{"role": "user", "content": translate_prompt(title_ko, segments, hints)}]
        last_errors: list[str] = []
        for attempt in range(1, self.max_attempts + 1):
            data = self._call(messages)
            out = {str(x["id"]): x["text"] for x in data.get("segments", []) if "id" in x and "text" in x}
            errors, notes = check_segments(segments, out)
            if not (data.get("title") or "").strip() and title_ko.strip():
                errors.append("title이 비어 있습니다.")
            if not errors:
                return BatchResult(title=data["title"].strip(), segments=out,
                                   flagged=parse_flags(data.get("flagged_terms")), notes=notes)
            last_errors = errors
            log.warning("번역 응답 검사 실패 (%d/%d): %s", attempt, self.max_attempts, errors)
            messages += [{"role": "assistant", "content": f"(previous answer: {data})"[:4000]},
                         {"role": "user", "content": correction_message(errors)}]
        raise TranslateError("bad_output", "번역 결과가 형식 검사를 통과하지 못했습니다: " + " / ".join(last_errors))

    def _call(self, messages: list[dict]) -> dict:
        try:
            resp = self.client.messages.create(
                model=self.model, max_tokens=self.max_tokens, system=TRANSLATE_SYSTEM, messages=messages,
                tools=[TOOL], tool_choice={"type": "tool", "name": TOOL["name"]})
        except Exception as e:  # SDK 예외를 담당자용 설명으로 바꾼다
            raise wrap_api_error(e, "Claude") from e
        if getattr(resp, "stop_reason", None) == "max_tokens":
            raise TranslateError("too_long", "기사가 너무 길어 번역이 중간에 끊겼습니다.")
        for block in resp.content:
            if getattr(block, "type", None) == "tool_use":
                return dict(block.input)
        raise TranslateError("bad_output", "Claude가 번역 결과를 정해진 형식으로 돌려주지 않았습니다.")
