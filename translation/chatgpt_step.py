"""교정 (ChatGPT). 국문 원문·용어표와 대조해 오역·누락·용어를 고치고 문법·문체를 다듬는다."""
import json

from common.config import Settings, get_settings, require
from common.logging import get_logger

from .base import BatchResult, TranslateError, check_segments, parse_flags, wrap_api_error
from .prompts import PROOFREAD_SCHEMA, PROOFREAD_SYSTEM, correction_message, proofread_prompt
from .segments import Segment

log = get_logger("translation.chatgpt")


class GPTProofreader:
    def __init__(self, client, model: str, max_attempts: int = 3):
        self.client, self.model, self.max_attempts = client, model, max_attempts

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> "GPTProofreader":
        s = require("OPENAI_API_KEY", "OPENAI_MODEL", settings=settings or get_settings())
        try:
            import openai
        except ImportError:
            raise TranslateError("setup", "openai 패키지가 없습니다. `pip install -r requirements.txt`를 실행하세요.")
        return cls(openai.OpenAI(api_key=s.openai_api_key, max_retries=3, timeout=120.0), s.openai_model)

    def proofread(self, title_ko: str, title_en: str, pairs: list[tuple[Segment, str]], hints: list[str],
                  flagged: list[dict]) -> BatchResult:
        segments = [s for s, _ in pairs]
        messages = [{"role": "system", "content": PROOFREAD_SYSTEM},
                    {"role": "user", "content": proofread_prompt(title_ko, title_en, pairs, hints, flagged)}]
        last_errors: list[str] = []
        for attempt in range(1, self.max_attempts + 1):
            data = self._call(messages)
            out = {str(x["id"]): x["text"] for x in data.get("segments", []) if "id" in x and "text" in x}
            errors, notes = check_segments(segments, out)
            if not (data.get("title") or "").strip() and title_en.strip():
                errors.append("title이 비어 있습니다.")
            if not errors:
                changes = [f"{c['id']}: {c['note']}" for c in data.get("changes", []) if c.get("id") and c.get("note")]
                return BatchResult(title=data["title"].strip(), segments=out,
                                   flagged=parse_flags(data.get("flagged_terms")), notes=changes + notes)
            last_errors = errors
            log.warning("교정 응답 검사 실패 (%d/%d): %s", attempt, self.max_attempts, errors)
            messages += [{"role": "assistant", "content": json.dumps(data, ensure_ascii=False)[:6000]},
                         {"role": "user", "content": correction_message(errors)}]
        raise TranslateError("bad_output", "교정 결과가 형식 검사를 통과하지 못했습니다: " + " / ".join(last_errors))

    def _call(self, messages: list[dict]) -> dict:
        try:
            resp = self.client.chat.completions.create(
                model=self.model, messages=messages,
                response_format={"type": "json_schema",
                                 "json_schema": {"name": "proofread_result", "strict": True,
                                                 "schema": PROOFREAD_SCHEMA}})
        except Exception as e:
            raise wrap_api_error(e, "OpenAI") from e
        choice = resp.choices[0]
        if getattr(choice, "finish_reason", None) == "length":
            raise TranslateError("too_long", "기사가 너무 길어 교정이 중간에 끊겼습니다.")
        if getattr(choice.message, "refusal", None):
            raise TranslateError("bad_output", "ChatGPT가 교정을 거부했습니다.")
        try:
            return json.loads(choice.message.content)
        except (TypeError, ValueError):
            raise TranslateError("bad_output", "ChatGPT가 교정 결과를 정해진 형식으로 돌려주지 않았습니다.")
