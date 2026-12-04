"""기사 본문에서 직제기구표 기관명을 찾는다.

번역 프롬프트에 "이 기사에 나온 기관명과 공식 영문명"을 힌트로 넣고, 번역 결과가 공식 영문명을 지켰는지
검사하는 데 쓴다. 용어표 파일(glossary.json)이 바뀌면(화면에서 갱신) 다음 호출부터 자동 반영된다.

매칭 규칙
- 긴 이름 우선: `인문대학행정팀`이 `인문대학`보다 먼저. 겹치는 짧은 이름은 버린다.
- 앞 경계: 바로 앞 글자가 한글·영문·숫자면 불일치. (`서울대학교` 안의 `대학`을 잡지 않는다)
- 뒤 경계: 바로 뒤가 한글이면 조사(`은/는/에서/으로` 등), `장`(팀장·처장), 학과 끝말(`과/학부/전공`)일 때만 일치.
  (`대학원생`, `대학교`의 `대학원`·`대학`은 잡지 않는다)
- 영문명이 둘 이상인 항목(ambiguous)은 확정하지 않고 표시해 돌려준다.
"""
import json
import re
from dataclasses import dataclass, field
from pathlib import Path

from .errors import GlossaryError

GLOSSARY_PATH = Path(__file__).resolve().parent / "glossary.json"

# 긴 것부터 비교해야 하므로 길이 내림차순
PARTICLES = sorted([
    "에서는", "으로는", "에서도", "에서", "에게", "에는", "에도", "으로", "부터", "까지", "보다", "처럼", "이라", "이다",
    "이며", "이고", "라는", "라고", "과의", "와의", "인", "은", "는", "이", "가", "을", "를", "의", "에", "와", "과",
    "로", "도", "만", "께", "며", "고", "라", "장",
    # 학과·학부 이름의 끝말. 직제기구표에는 '경영학'처럼 끝말이 빠진 이름으로 있지만 기사에는 '경영학부'로 나온다
    "학과", "학부", "전공", "부",
], key=len, reverse=True)
_WORDCHAR = re.compile(r"[0-9A-Za-z가-힣]")
_HANGUL = re.compile(r"[가-힣]")


# 직제기구표의 분류 제목(예: '대학' = Colleges)은 기사에서 '대학 발전'처럼 일반 단어로 쓰인다. 공식 명칭이 아니므로 찾지 않는다.
GENERIC_TERMS = {"대학", "대학본부", "부속기관", "부설연구기관", "부속교육기관", "기타기관", "전문대학원", "특수대학원"}


@dataclass
class Match:
    ko: str
    en: str
    start: int
    end: int
    ambiguous: bool = False
    alternatives: list[str] = field(default_factory=list)
    sources: list[str] = field(default_factory=list)
    note: str = ""  # 출처 설명(예: '서강대 공식 영문 사이트의 총장 인사말'). 힌트와 확인 항목에 쓴다


def _current_path() -> Path:
    from .build import glossary_dir  # build는 openpyxl을 쓰므로 필요할 때 불러온다
    return glossary_dir() / "glossary.json"


class Glossary:
    """용어표. 파일이 바뀌면 다음 조회 때 다시 읽는다."""

    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else _current_path()
        self._mtime = None
        self._entries: dict[str, dict] = {}
        self.meta: dict = {}

    def _load(self) -> None:
        try:
            mtime = self.path.stat().st_mtime_ns
        except FileNotFoundError:
            raise GlossaryError("용어표 파일(glossary/glossary.json)이 없습니다. `python -m glossary.build`로 직제기구표에서 만들거나, "
                                "화면의 용어표 갱신에서 직제기구표 파일을 올려 주세요.") from None
        if mtime == self._mtime:
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            entries = {e["ko"]: e for e in data["entries"]}
            for e in entries.values():
                e["en"]  # 영문명이 없는 항목도 손상으로 본다
        except (ValueError, KeyError, TypeError, AttributeError) as e:
            raise GlossaryError("용어표 파일이 손상되었습니다. 용어표 갱신 화면의 '이전 버전으로 되돌리기'를 쓰거나 "
                                f"`python -m glossary.build`로 다시 만드세요. (원인: {type(e).__name__})") from e
        self._entries = entries
        self.meta = data.get("meta", {})
        self._terms = sorted(self._entries, key=len, reverse=True)
        self._mtime = mtime

    @property
    def source_file(self) -> str | None:
        self._load()
        return self.meta.get("source_file")

    def get(self, ko: str) -> dict | None:
        self._load()
        return self._entries.get(ko)

    def find(self, text: str) -> list[Match]:
        """text에서 용어를 모두 찾아 위치순으로 돌려준다."""
        self._load()
        return find_terms(text, self._entries, GENERIC_TERMS)


def find_terms(text: str, entries: dict[str, dict], skip=frozenset()) -> list[Match]:
    """entries({한글명: {en, ambiguous, alternatives, sources}})의 이름을 text에서 모두 찾는다.
    긴 이름이 우선이고 겹치는 짧은 이름은 버린다. 결과는 위치순."""
    candidates: list[Match] = []
    for term in sorted(entries, key=len, reverse=True):
        if term in skip:
            continue
        start = text.find(term)
        while start != -1:
            end = start + len(term)
            if _boundary_ok(text, start, end):
                e = entries[term]
                candidates.append(Match(term, e["en"], start, end, bool(e.get("ambiguous")),
                                        list(e.get("alternatives", [])), list(e.get("sources", [])), e.get("note", "")))
            start = text.find(term, start + 1)
    accepted: list[Match] = []
    for m in sorted(candidates, key=lambda m: (-(m.end - m.start), m.start)):
        if all(m.end <= a.start or m.start >= a.end for a in accepted):
            accepted.append(m)
    return sorted(accepted, key=lambda m: m.start)


def merge_matches(official: list[Match], confirmed: list[Match], extra: list[Match] | None = None) -> list[Match]:
    """직제기구표 결과에 '담당자가 확인한 명칭'과 건물 목록(extra)을 더한다.

    우선순위: 직제기구표(공식 자료) > 담당자가 확인한 명칭 > 건물 목록. 다만 영문명이 둘 이상이라 확정되지 않은
    항목(예: 대학원)은 담당자가 정한 명칭이 겹치면 담당자가 정한 것을 쓴다. 우선순위가 낮은 쪽의 겹치는 항목은 버린다.
    """
    def overlap(a: Match, b: Match) -> bool:
        return not (a.end <= b.start or a.start >= b.end)

    out = [m for m in official if not (m.ambiguous and any(overlap(m, c) for c in confirmed))]
    out += [c for c in confirmed if all(not overlap(c, o) for o in out)]
    out += [b for b in (extra or []) if all(not overlap(b, o) for o in out)]
    return sorted(out, key=lambda m: m.start)


def source_url(m: Match) -> str | None:
    """이 명칭의 출처가 웹 주소이면(건물 목록) 그 주소."""
    return next((s for s in m.sources if s.startswith("http")), None)


def _boundary_ok(text: str, start: int, end: int) -> bool:
    if start > 0 and _WORDCHAR.match(text[start - 1]):
        return False
    if end < len(text) and _HANGUL.match(text[end]):
        rest = text[end:]
        return any(rest.startswith(p) for p in PARTICLES)
    return True


def unique_terms(matches: list[Match]) -> list[Match]:
    """같은 용어가 여러 번 나와도 한 번만 (처음 등장 순)."""
    seen: set[str] = set()
    out = []
    for m in matches:
        if m.ko not in seen:
            seen.add(m.ko)
            out.append(m)
    return out


def hint_lines(matches: list[Match]) -> list[str]:
    """번역 프롬프트에 넣을 줄. 영문명이 확정되지 않은 항목은 그렇게 표시한다."""
    lines = []
    for m in unique_terms(matches):
        if m.ambiguous:
            alts = " / ".join([m.en, *m.alternatives])
            lines.append(f"{m.ko} → (공식 영문명 미확정: {alts}) 서강대 조직을 가리키면 확정하지 말고 flagged_terms에 올릴 것")
        elif "confirmed" in m.sources:
            lines.append(f"{m.ko} → {m.en} (담당자가 이전에 확인한 명칭)")
        elif source_url(m):
            lines.append(f"{m.ko} → {m.en} ({m.note or '서강대 공식 홈페이지'})")
        else:
            lines.append(f"{m.ko} → {m.en}")
    return lines


def _norm_en(s: str) -> str:
    return re.sub(r"\s+", " ", s.lower().replace("&", " and ")).strip()


def missing_official_names(matches: list[Match], english_text: str) -> list[Match]:
    """한글 본문에 있는 확정 용어의 공식 영문명이 영문 결과에 없는 경우를 돌려준다.

    모델이 공식 명칭 대신 자기 표현으로 바꿨는지 잡아내는 안전장치다. (태그는 무시하고 대소문자도 무시)
    """
    plain = _norm_en(re.sub(r"<[^>]+>", " ", english_text))

    def present(en: str) -> bool:
        # 공식 영문명 끝의 괄호(예: 'Graduate School of MOT(Management of Technology)')는 빼고 써도 인정한다
        base = re.sub(r"\s*\([^)]*\)\s*$", "", en)
        return any(_norm_en(v) in plain for v in {en, base} if v)

    return [m for m in unique_terms(matches) if not m.ambiguous and not present(m.en)]
