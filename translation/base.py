"""번역·교정 단계 공통: 오류 종류, 결과 형식, 응답 검사, 문단 묶음 나누기."""
import re
from dataclasses import dataclass, field

from .segments import Segment, inline_tags, plain_text


class TranslateError(RuntimeError):
    """번역·교정 실패. message는 담당자에게 보여 줄 수 있는 설명이다.

    kind: setup | auth | rate_limit | network | model | bad_request | too_long | bad_output | api
    """

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


@dataclass
class Flag:
    """모델이 '확정하지 않았다'고 보고한 명칭."""
    term_ko: str
    tentative_en: str


@dataclass
class BatchResult:
    title: str | None = None
    segments: dict[str, str] = field(default_factory=dict)
    flagged: list[Flag] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)  # 검사에서 나온 참고 사항(숫자 누락 가능성 등), 교정 메모


def wrap_api_error(e: Exception, provider: str) -> TranslateError:
    """SDK 예외 → 담당자가 이해할 수 있는 설명. (SDK가 이미 일시적 오류는 재시도한 뒤의 최종 실패)"""
    name = type(e).__name__
    detail = str(e)[:300]
    if name in ("AuthenticationError", "PermissionDeniedError"):
        return TranslateError("auth", f"{provider} API 키가 올바르지 않거나 권한이 없습니다. .env의 키를 확인하세요.")
    if name == "RateLimitError":
        return TranslateError("rate_limit", f"{provider} 사용 한도를 넘었습니다. 잠시 뒤 다시 시도하거나 요금·한도를 확인하세요.")
    if name in ("APIConnectionError", "APITimeoutError"):
        return TranslateError("network", f"{provider} 서버에 연결하지 못했습니다. 인터넷 연결을 확인하세요.")
    if name == "NotFoundError":
        return TranslateError("model", f"{provider} 모델을 찾을 수 없습니다. .env의 모델 이름을 확인하세요. ({detail})")
    if name == "BadRequestError":
        return TranslateError("bad_request", f"{provider} 요청이 거부되었습니다. (잔액 부족 등일 수 있음) {detail}")
    return TranslateError("api", f"{provider} 호출 중 오류가 발생했습니다. ({name}: {detail})")


# 숫자 중 "11월"의 11처럼 달(月)을 나타내는 것은 영어에서 November처럼 바뀌므로 검사하지 않는다
_NUM_WORDS = {
    0: ["zero"], 1: ["one", "first", "single", "once"], 2: ["two", "second", "twice", "both", "double", "dual"],
    3: ["three", "third", "triple"], 4: ["four", "fourth"], 5: ["five", "fifth"], 6: ["six", "sixth"],
    7: ["seven", "seventh"], 8: ["eight", "eighth"], 9: ["nine", "ninth"], 10: ["ten", "tenth"],
    11: ["eleven", "eleventh"], 12: ["twelve", "twelfth"], 13: ["thirteen"], 14: ["fourteen"], 15: ["fifteen"],
    16: ["sixteen"], 17: ["seventeen"], 18: ["eighteen"], 19: ["nineteen"], 20: ["twenty", "twentieth"],
}
_NUM = re.compile(r"(?:\d[\d,\.]*\d|\d)(?![\d,\.]*\s*월)")


def check_segments(source: list[Segment], out: dict[str, str]) -> tuple[list[str], list[str]]:
    """모델 응답 검사. (오류 목록, 참고 목록)

    오류(다시 요청해야 함): 번호 누락·추가, 빈 번역, 링크 주소 불일치.
    참고(기록만): 원문의 숫자가 번역문에 없음(표기가 달라졌을 수도 있다).
    """
    errors, notes = [], []
    src_ids = [s.id for s in source]
    missing = [i for i in src_ids if i not in out]
    extra = [i for i in out if i not in src_ids]
    if missing:
        errors.append(f"다음 번호의 번역이 없습니다: {', '.join(missing)}")
    if extra:
        errors.append(f"원문에 없는 번호가 있습니다: {', '.join(extra)}")
    for s in source:
        if s.id not in out:
            continue
        text = out[s.id]
        if not plain_text(text).strip() and plain_text(s.html).strip():
            errors.append(f"{s.id}: 번역이 비어 있습니다.")
            continue
        _, src_links = inline_tags(s.html)
        _, out_links = inline_tags(text)
        if sorted(src_links) != sorted(out_links):
            errors.append(f"{s.id}: 링크 주소(href)가 원문과 다릅니다. 원문 링크를 그대로 유지하세요.")
        out_plain = plain_text(text).replace(",", "")
        out_lower = out_plain.lower()
        for num in _NUM.findall(plain_text(s.html)):
            n = num.replace(",", "")
            if n in out_plain:
                continue
            if n.isdigit() and int(n) in _NUM_WORDS and re.search(r"\b(" + "|".join(_NUM_WORDS[int(n)]) + r")\b", out_lower):
                continue  # 영어는 작은 숫자를 단어로 쓴다: 제1저자 → first author, ISO 3종 → three
            notes.append(f"{s.id}: 원문의 숫자 '{num}'이 번역문에 보이지 않습니다.")
    return errors, notes


def make_batches(segments: list[Segment], budget_chars: int = 5000) -> list[list[Segment]]:
    """문단을 글자 수 기준으로 묶는다. 한 문단이 예산보다 길어도 혼자 한 묶음이 된다."""
    batches, cur, size = [], [], 0
    for s in segments:
        if cur and size + len(s.html) > budget_chars:
            batches.append(cur)
            cur, size = [], 0
        cur.append(s)
        size += len(s.html)
    if cur:
        batches.append(cur)
    return batches


def parse_flags(raw) -> list[Flag]:
    flags = []
    for f in raw or []:
        ko, en = (f.get("term_ko") or "").strip(), (f.get("tentative_en") or "").strip()
        if ko and en:
            flags.append(Flag(ko, en))
    return flags
