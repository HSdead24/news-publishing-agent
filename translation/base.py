"""번역·교정 단계 공통: 오류 종류, 결과 형식, 응답 검사, 문단 묶음 나누기."""
import re
from dataclasses import dataclass, field

from common.config import evaluation_key_in_use, where

# 평가용 키(Windows 평가판에 들어 있음)로 부르다 실패했을 때 덧붙이는 안내
EVALUATION_HINT = (" 이 앱에 들어 있는 평가용 API 키의 사용 한도를 넘었거나 사용 기간이 끝났을 수 있습니다."
                   " 메뉴의 설정에서 본인 API 키로 교체하세요.")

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
    evaluation = evaluation_key_in_use(provider)
    if name in ("AuthenticationError", "PermissionDeniedError"):
        if evaluation:
            return TranslateError("auth", f"{provider} API 키를 쓸 수 없습니다." + EVALUATION_HINT)
        return TranslateError("auth", f"{provider} API 키가 올바르지 않거나 권한이 없습니다. "
                             + where(".env의 키를 확인하세요.", "메뉴의 설정에서 API 키를 확인하세요."))
    if name == "RateLimitError":
        return TranslateError("rate_limit", f"{provider} 사용 한도를 넘었습니다. 잠시 뒤 다시 시도하거나 요금·한도를 확인하세요."
                             + (EVALUATION_HINT if evaluation
                                else where("", " 다른 키로 바꾸려면 메뉴의 설정에서 교체하세요.")))
    if name in ("APIConnectionError", "APITimeoutError"):
        return TranslateError("network", f"{provider} 서버에 연결하지 못했습니다. 인터넷 연결을 확인하세요.")
    if name == "NotFoundError":
        return TranslateError("model", f"{provider} 모델을 찾을 수 없습니다. "
                             + where(".env의 모델 이름을 확인하세요.", "메뉴의 설정에서 모델 이름을 확인하거나 비워 두세요.")
                             + f" ({detail})")
    if name == "BadRequestError":
        return TranslateError("bad_request", f"{provider} 요청이 거부되었습니다. (잔액 부족 등일 수 있음)"
                             + (EVALUATION_HINT if evaluation else "") + f" {detail}")
    return TranslateError("api", f"{provider} 호출 중 오류가 발생했습니다. ({name}: {detail})")


# 숫자 중 "11월"의 11처럼 달(月)을 나타내는 것은 영어에서 November처럼 바뀌므로 검사하지 않는다
_NUM_WORDS = {
    0: ["zero"], 1: ["first", "single", "once"], 2: ["two", "second", "twice", "both", "double", "dual"],
    3: ["three", "third", "triple"], 4: ["four", "fourth"], 5: ["five", "fifth"], 6: ["six", "sixth"],
    7: ["seven", "seventh"], 8: ["eight", "eighth"], 9: ["nine", "ninth"], 10: ["ten", "tenth"],
    11: ["eleven", "eleventh"], 12: ["twelve", "twelfth"], 13: ["thirteen"], 14: ["fourteen"], 15: ["fifteen"],
    16: ["sixteen"], 17: ["seventeen"], 18: ["eighteen"], 19: ["nineteen"], 20: ["twenty", "twentieth"],
}
_KUNIT = {"백": 1e2, "천": 1e3, "만": 1e4, "억": 1e8, "조": 1e12}
_KNUM = re.compile(r"(\d[\d,]*(?:\.\d+)?)\s*([백천만억조])(?:\s*([만억]))?")
_EUNIT = {"trillion": 1e12, "billion": 1e9, "million": 1e6, "thousand": 1e3, "hundred": 1e2}
_ENUM = re.compile(r"(?<![\d.,])(\d[\d,]*(?:\.\d+)?)(?!\d)\s*(trillion|billion|million|thousand|hundred)?", re.I)
_ONES = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen "
    "eighteen nineteen".split())}
_TENS = {w: 10 * i for i, w in enumerate("_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()) if w != "_"}
_BIG = {"thousand": 1e3, "million": 1e6, "billion": 1e9, "trillion": 1e12}
_SCALE_WORDS = {"hundred", *_BIG}
_PRONOUN_BEFORE = {"no", "any", "every", "some", "the", "this", "that", "which", "each", "another", "such", "whichever"}
_PRONOUN_AFTER = {"another", "who", "whom", "whose", "s"}


def _word_values(text: str) -> set[float]:
    """영어 숫자 단어를 값으로: 'thirty-five'→35, 'one hundred and fifty'→150, 'two thousand'→2000, 'thirty million'→3e7."""
    vals, total, cur, last, active = set(), 0.0, 0.0, None, False

    def flush():
        nonlocal total, cur, last, active
        if active:
            vals.add(total + cur)
        total, cur, last, active = 0.0, 0.0, None, False

    toks = re.findall(r"[a-z]+", text.lower())
    for i, w in enumerate(toks):
        prev, nxt = toks[i - 1] if i else "", toks[i + 1] if i + 1 < len(toks) else ""
        if w == "one" and nxt not in _SCALE_WORDS and (prev in _PRONOUN_BEFORE or nxt in _PRONOUN_AFTER):
            flush()  # 'no one', 'the one who', 'one another': 대명사이지 숫자가 아니다
            continue
        if w in _ONES or w in _TENS:
            v = _ONES.get(w, _TENS.get(w))
            # 'two three'은 두 개의 숫자, 'twenty three'·'one hundred five'는 하나의 숫자
            if last in ("ones", "teens") or (last == "tens" and v >= 10) or (last == "ones0" and v < 10):
                flush()
            cur += v
            last = "tens" if w in _TENS else ("teens" if 10 <= v < 20 else "ones")
            active = True
        elif w in _SCALE_WORDS and not active and prev in ("a", "an"):
            cur, active, last = 1.0, True, "ones"  # 'a hundred', 'a thousand'
            if w == "hundred":
                cur, last = 100.0, "hundred"
            else:
                total, cur, last = _BIG[w], 0.0, "scale"
        elif w == "hundred" and active:
            cur = (cur or 1) * 100
            last = "hundred"
        elif w in _BIG and active:
            total += (cur or 1) * _BIG[w]
            cur, last = 0.0, "scale"
        elif w == "and" and active and last in ("hundred", "scale"):
            continue
        else:
            flush()
    flush()
    return vals


def english_values(text: str) -> set[float]:
    """영문에 나온 숫자를 값으로 모은다. 글자가 겹치는 것(15와 150)이 아니라 값이 같은지로 비교하기 위해서다."""
    vals = set()
    for m in _ENUM.finditer(text):
        try:
            v = float(m.group(1).replace(",", ""))
        except ValueError:
            continue
        vals.add(round(v, 2))
        if m.group(2):
            vals.add(round(v * (_EUNIT[m.group(2).lower()]), 2))
    return vals | {round(v, 2) for v in _word_values(text)}


def converted_numbers(src: str, out: str, en_vals: set[float] | None = None) -> set[str]:
    """원문의 '3,000만', '9천만', '1.5억'을 값으로 환산해, 영문에 같은 값('30 million', '90,000,000')이 있으면
    그 원문 숫자 표기('3,000', '9', '1.5')를 돌려준다. 단위 환산은 번역 오류가 아니므로 검사에서 뺀다."""
    en_vals = english_values(out) if en_vals is None else en_vals
    covered = set()
    for m in _KNUM.finditer(src):
        v = float(m.group(1).replace(",", "")) * _KUNIT[m.group(2)] * (_KUNIT[m.group(3)] if m.group(3) else 1)
        if round(v, 2) in en_vals:
            covered.add(m.group(1).replace(",", ""))
    return covered


_NUM = re.compile(r"(?:\d[\d,\.]*\d|\d)(?![\d,\.]*\s*월)")

# 한글 숫자(한 명, 두 팀, 세 번째, 삼 학년)는 뒤에 세는 말이 올 때만 숫자로 본다.
# '하나은행', '이번', '일(날짜)', '한편'처럼 숫자가 아닌 말을 숫자로 오해하지 않기 위해서다.
_NATIVE = {"열한": 11, "열두": 12, "스무": 20, "다섯": 5, "여섯": 6, "일곱": 7, "여덟": 8, "아홉": 9,
           "열": 10, "한": 1, "두": 2, "세": 3, "네": 4}
_COUNTERS = ("명|분|개월|개|곳|팀|번|회|건|편|점|권|대|채|마리|차례|가지|달|주|시간|그루|사람|학과|나라|국가|기관|"
             "학교|대학|학생|교수|단체|기업|분야|부문|종|곡|작품|과목|강좌|동문|연구원|위원|곳")
_KNATIVE = re.compile(r"(?<![가-힣])(" + "|".join(sorted(_NATIVE, key=len, reverse=True)) + r")\s(?=(?:" + _COUNTERS + "))")
_SINO = {"일": 1, "삼": 3, "사": 4, "오": 5, "육": 6, "칠": 7, "팔": 8, "구": 9, "이": 2}
_KSINO = re.compile(r"(?<![가-힣])([이삼사오육칠팔구]?십[일삼사오육칠팔구]?|[일삼사오육칠팔구])\s?(?=학년|학기|주년|개월)")


def _sino_value(w: str) -> int:
    total, d = 0, 0
    for ch in w:
        if ch == "십":
            total += (d or 1) * 10
            d = 0
        else:
            d = _SINO[ch]
    return total + d


def korean_numbers(text: str) -> list[tuple[str, int, bool]]:
    """원문의 한글 숫자 → (원문 표기, 값, '한'이어서 영어 a/an도 허용하는지)."""
    found = [(m.group(1), _NATIVE[m.group(1)], m.group(1) == "한") for m in _KNATIVE.finditer(text)]
    found += [(m.group(1), _sino_value(m.group(1)), False) for m in _KSINO.finditer(text)]
    return found


_HANGUL = re.compile(r"[가-힣]")
_LATIN = re.compile(r"[A-Za-z]")


def looks_untranslated(text: str) -> bool:
    """영문이어야 할 결과에 한글이 많이 남아 있으면(원문을 그대로 돌려준 경우 등) True.
    이름·행사명 등을 괄호에 한글로 병기한 정도(한글이 영문보다 훨씬 적음)는 통과시킨다."""
    plain = plain_text(text)
    ko, en = len(_HANGUL.findall(plain)), len(_LATIN.findall(plain))
    return ko >= 4 and ko > en * 0.3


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
        if looks_untranslated(text) and _HANGUL.search(plain_text(s.html)):
            errors.append(f"{s.id}: 영어로 번역되지 않고 한국어가 그대로 남아 있습니다. 영어로만 쓰세요.")
            continue
        _, src_links = inline_tags(s.html)
        _, out_links = inline_tags(text)
        if sorted(src_links) != sorted(out_links):
            errors.append(f"{s.id}: 링크 주소(href)가 원문과 다릅니다. 원문 링크를 그대로 유지하세요.")
        out_plain = plain_text(text).replace(",", "")
        out_lower = out_plain.lower()
        en_vals = english_values(out_plain)
        converted = converted_numbers(plain_text(s.html), out_plain, en_vals)
        for num in _NUM.findall(plain_text(s.html)):
            n = num.replace(",", "")
            try:
                if round(float(n), 2) in en_vals or n in converted:
                    continue  # 값이 같으면 표기가 달라도(three, thirty-five, 30 million) 오류가 아니다
            except ValueError:
                if n in out_plain:  # 날짜 표기 등 값으로 읽을 수 없는 것은 글자 그대로 있는지만 본다
                    continue
            if n == "1" and re.search(r"\b(a|an)\b", out_lower):
                continue  # 1명 → a professor (뉴스 문체에서 자연스러운 표현이라 허용. 1에 대한 검사는 그만큼 약하다)
            if n.isdigit() and int(n) in _NUM_WORDS and re.search(r"\b(" + "|".join(_NUM_WORDS[int(n)]) + r")\b", out_lower):
                continue  # 영어는 작은 숫자를 단어로 쓴다: 제1저자 → first author, ISO 3종 → three
            notes.append(f"{s.id}: 원문의 숫자 '{num}'이 번역문에 보이지 않습니다.")
        for label, value, indefinite in korean_numbers(plain_text(s.html)):
            if float(value) in en_vals:
                continue
            if indefinite and re.search(r"\b(a|an)\b", out_lower):
                continue  # 한 명 → a professor
            if value in _NUM_WORDS and re.search(r"\b(" + "|".join(_NUM_WORDS[value]) + r")\b", out_lower):
                continue  # 세 번째 → third, 두 번 → twice
            notes.append(f"{s.id}: 원문의 한글 숫자 '{label}'(={value})이 번역문에 보이지 않습니다.")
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
