"""교정 단계. 국문 원문·용어표와 대조해 오역·누락·용어를 고치고 영문 문법·문체를 다듬는다.

번역 단계와 마찬가지로 서비스(backend)와 상관없이 같은 규칙으로 일한다: 응답을 검사해 문제가 있으면 이유를
알려 주고 다시 요청한다(최대 3번). 교정한 부분은 한국어 메모(changes)로 남긴다.
"""
import json

from common.logging import get_logger

from .base import BatchResult, TranslateError, check_segments, looks_untranslated, parse_flags
from .prompts import PROOFREAD_SCHEMA, PROOFREAD_SYSTEM, correction_message, proofread_prompt
from .segments import Segment

log = get_logger("translation.proofread")


class Proofreader:
    def __init__(self, backend, max_attempts: int = 3):
        self.backend, self.max_attempts = backend, max_attempts

    @property
    def model(self) -> str:
        return self.backend.model

    def proofread(self, title_ko: str, title_en: str, pairs: list[tuple[Segment, str]], hints: list[str],
                  flagged: list[dict]) -> BatchResult:
        segments = [s for s, _ in pairs]
        messages = [{"role": "user", "content": proofread_prompt(title_ko, title_en, pairs, hints, flagged)}]
        last_errors: list[str] = []
        for attempt in range(1, self.max_attempts + 1):
            data = self.backend.json(PROOFREAD_SYSTEM, messages, PROOFREAD_SCHEMA, "submit_proofread")
            out = {str(x["id"]): x["text"] for x in data.get("segments", []) if "id" in x and "text" in x}
            errors, notes = check_segments(segments, out)
            if not (data.get("title") or "").strip() and title_en.strip():
                errors.append("title이 비어 있습니다.")
            elif looks_untranslated(data.get("title") or ""):
                errors.append("title이 영어로 번역되지 않고 한국어가 그대로 남아 있습니다.")
            if not errors:
                changes = [f"{c['id']}: {c['note']}" for c in data.get("changes", []) if c.get("id") and c.get("note")]
                return BatchResult(title=data["title"].strip(), segments=out,
                                   flagged=parse_flags(data.get("flagged_terms")), notes=changes + notes)
            last_errors = errors
            log.warning("교정 응답 검사 실패 (%d/%d): %s", attempt, self.max_attempts, errors)
            messages += [{"role": "assistant", "content": json.dumps(data, ensure_ascii=False)[:6000]},
                         {"role": "user", "content": correction_message(errors)}]
        raise TranslateError("bad_output", "교정 결과가 형식 검사를 통과하지 못했습니다: " + " / ".join(last_errors))
