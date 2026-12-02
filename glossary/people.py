"""서강대 주요 인사의 공식 영문 표기 (서강대 공식 영문 사이트 근거).

한국 사람 이름에는 하나의 정답 영문 표기가 없고, 같은 한글 이름이어도 사람마다 철자가 다르다(동명이인).
그래서 '한글 이름 → 영문 표기'를 그대로 외워 쓰지 않고, 이름 옆에 직함(context)이 함께 있을 때만 적용한다.
예: '심종혁 총장'은 적용하지만 '심종혁 교수'(다른 사람일 수 있음)는 적용하지 않는다.
"""
import json
import re
from pathlib import Path

from .errors import GlossaryError
from .matcher import _HANGUL, _WORDCHAR, PARTICLES, Match

PEOPLE_PATH = Path(__file__).resolve().parent / "people.json"
WINDOW = 8  # 이름 앞뒤로 직함을 찾는 글자 수


class PeopleDirectory:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else PEOPLE_PATH
        self._mtime = None
        self._entries: list[dict] = []
        self._url = ""

    def _load(self) -> None:
        try:
            mtime = self.path.stat().st_mtime_ns
        except FileNotFoundError:
            self._entries, self._mtime = [], None  # 목록이 없어도 번역은 된다
            return
        if mtime == self._mtime:
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            self._url = data["meta"]["source_en"]
            self._entries = [{"ko": e["ko"], "en": e["en"], "context": re.compile(e["context"]), "note": e.get("note", "")}
                             for e in data["entries"]]
        except (ValueError, KeyError, TypeError, re.error) as e:
            raise GlossaryError("인물 목록 파일(glossary/people.json)이 손상되었습니다. 파일을 고치거나 지워 주세요.") from e
        self._mtime = mtime

    def find(self, text: str) -> list[Match]:
        self._load()
        out: list[Match] = []
        for e in self._entries:
            for m in re.finditer(re.escape(e["ko"]), text):
                start, end = m.span()
                if start > 0 and _WORDCHAR.match(text[start - 1]):
                    continue
                nxt = text[end:]
                # 이름 바로 뒤가 한글이면 조사이거나 직함(예: 심종혁총장)일 때만
                if nxt and _HANGUL.match(nxt[0]) and not (any(nxt.startswith(p) for p in PARTICLES) or e["context"].match(nxt)):
                    continue
                if not e["context"].search(text[max(0, start - WINDOW): end + WINDOW]):
                    continue  # 직함이 옆에 없으면 동명이인일 수 있어 적용하지 않는다
                out.append(Match(e["ko"], e["en"], start, end, False, [], [self._url], e["note"]))
        return sorted(out, key=lambda x: x.start)
