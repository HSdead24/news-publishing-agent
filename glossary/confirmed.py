"""담당자가 확인한 명칭 목록 (직제기구표와 따로 보관).

담당자가 영문명을 확인·확정한 명칭(외부 기관 포함)을 저장해 두고, 다음 기사부터는 용어표처럼 그대로 적용해
다시 묻지 않는다. 쓸수록 확인 부담이 줄어든다.

- 직제기구표(공식 자료)가 먼저다. 직제기구표에 확정된 영문명이 있는 이름은 여기에 저장하지 않는다.
  (영문명이 둘 이상이라 확정되지 않은 항목, 예: `대학원`은 담당자가 정한 것이 우선한다.)
- 직제기구표를 갱신해도 이 목록은 바뀌지 않는다.
- 같은 이름에 다른 영문명을 저장하면 새 값으로 바뀌고 이전 값(previous_en)을 알려 준다.
"""
from common.store import Store

from .matcher import Glossary, Match, find_terms

MAX_TERM = 80
MAX_EN = 200


class ConfirmedTerms:
    def __init__(self, store: Store, glossary: Glossary | None = None):
        self.store = store
        self.glossary = glossary or Glossary()

    def find(self, text: str) -> list[Match]:
        entries = {t["term_ko"]: {"en": t["en"], "ambiguous": False, "alternatives": [], "sources": ["confirmed"]}
                   for t in self.store.list_confirmed()}
        return find_terms(text, entries)

    def list(self) -> list[dict]:
        return self.store.list_confirmed()

    def official_en(self, term_ko: str) -> str | None:
        """직제기구표에 확정된 영문명. 없거나 영문명이 둘 이상이면 None (담당자가 확인해 저장할 수 있다)."""
        entry = self.glossary.get((term_ko or "").strip())
        return entry["en"] if entry and not entry.get("ambiguous") else None

    def save(self, term_ko: str, en: str, article_id: str | None = None, note: str | None = None) -> dict:
        term_ko, en = (term_ko or "").strip(), (en or "").strip()
        if not term_ko or not en:
            raise ValueError("한글 명칭과 영문명을 모두 입력하세요.")
        if len(term_ko) > MAX_TERM or len(en) > MAX_EN:
            raise ValueError(f"명칭이 너무 깁니다. (한글 {MAX_TERM}자, 영문 {MAX_EN}자까지)")
        if any(c in en for c in "<>") or "\n" in term_ko or "\n" in en:
            raise ValueError("영문명에는 HTML 태그나 줄바꿈을 넣을 수 없습니다. 이름만 입력하세요.")
        official = self.official_en(term_ko)
        if official:
            raise ValueError(f"'{term_ko}'는 직제기구표에 공식 영문명({official})이 있는 이름입니다. "
                             "직제기구표가 우선이므로 저장하지 않습니다. 공식 영문명이 바뀌었다면 용어표를 갱신하세요.")
        return self.store.upsert_confirmed(term_ko, en, article_id, (note or None))

    def delete(self, term_ko: str) -> bool:
        return self.store.delete_confirmed((term_ko or "").strip())
