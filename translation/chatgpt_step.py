"""교정 (ChatGPT). 국문 원문·용어표와 대조해 오역·누락·용어를 고치고 문법·문체를 다듬는다."""
import json

from common.config import Settings, get_settings, require
from common.logging import get_logger

from .base import BatchResult, TranslateError, check_segments, parse_flags
from .openai_compat import GEMINI_BASE_URL, chat_json, make_client
from .prompts import PROOFREAD_SCHEMA, PROOFREAD_SYSTEM, correction_message, proofread_prompt
from .segments import Segment

log = get_logger("translation.chatgpt")


class GPTProofreader:
    """교정 단계. OpenAI(ChatGPT)가 기본이고, Gemini 같은 OpenAI 호환 서비스도 같은 코드로 쓴다."""

    def __init__(self, client, model: str, max_attempts: int = 3, label: str = "OpenAI"):
        self.client, self.model, self.max_attempts, self.label = client, model, max_attempts, label

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> "GPTProofreader":
        s = require("OPENAI_API_KEY", "OPENAI_MODEL", settings=settings or get_settings())
        return cls(make_client(s.openai_api_key), s.openai_model)

    @classmethod
    def gemini(cls, settings: Settings | None = None) -> "GPTProofreader":
        s = require("GEMINI_API_KEY", "GEMINI_MODEL", settings=settings or get_settings())
        return cls(make_client(s.gemini_api_key, GEMINI_BASE_URL), s.gemini_model, label="Gemini")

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
        return chat_json(self.client, self.model, messages, PROOFREAD_SCHEMA, "proofread_result", self.label)
