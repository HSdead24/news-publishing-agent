"""1차 번역 단계. 국문 문단들을 영문으로 옮기고 용어표의 공식 영문명을 쓰게 한다.

어떤 모델 서비스를 쓰는지는 backend(chat_backends.py)가 맡고, 이 단계는 서비스와 상관없이 같은 규칙으로 일한다:
- 응답을 검사해(문단 누락, 링크 주소 변경, 빈 번역) 문제가 있으면 이유를 알려 주고 다시 요청한다(최대 3번).
- 공식 영문명이 불확실한 이름은 임의로 정하지 않고 flagged_terms로 보고받는다.
"""
from common.logging import get_logger

from .base import BatchResult, TranslateError, check_segments, looks_untranslated, parse_flags
from .prompts import TRANSLATE_SCHEMA, TRANSLATE_SYSTEM, correction_message, translate_prompt
from .segments import Segment

log = get_logger("translation.translate")


class Translator:
    def __init__(self, backend, max_attempts: int = 3):
        self.backend, self.max_attempts = backend, max_attempts

    @property
    def model(self) -> str:
        return self.backend.model

    def translate(self, title_ko: str, segments: list[Segment], hints: list[str]) -> BatchResult:
        messages = [{"role": "user", "content": translate_prompt(title_ko, segments, hints)}]
        last_errors: list[str] = []
        for attempt in range(1, self.max_attempts + 1):
            data = self.backend.json(TRANSLATE_SYSTEM, messages, TRANSLATE_SCHEMA, "submit_translation")
            out = {str(x["id"]): x["text"] for x in data.get("segments", []) if "id" in x and "text" in x}
            errors, notes = check_segments(segments, out)
            if not (data.get("title") or "").strip() and title_ko.strip():
                errors.append("title이 비어 있습니다.")
            elif looks_untranslated(data.get("title") or ""):
                errors.append("title이 영어로 번역되지 않고 한국어가 그대로 남아 있습니다.")
            if not errors:
                return BatchResult(title=data["title"].strip(), segments=out,
                                   flagged=parse_flags(data.get("flagged_terms")), notes=notes)
            last_errors = errors
            log.warning("번역 응답 검사 실패 (%d/%d): %s", attempt, self.max_attempts, errors)
            messages += [{"role": "assistant", "content": f"(previous answer: {data})"[:4000]},
                         {"role": "user", "content": correction_message(errors)}]
        raise TranslateError("bad_output", "번역 결과가 형식 검사를 통과하지 못했습니다: " + " / ".join(last_errors))
