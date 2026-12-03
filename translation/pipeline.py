"""수집된 기사 → 번역(Claude) → 교정(ChatGPT) → 담당자 검토용 초안(Draft).

- 단계(translate, proofread)마다 결과를 저장해, 실패하면 실패한 단계부터 다시 한다. force=True면 처음부터 다시.
- 용어표에 없는 교내 조직명·영문명이 둘 이상인 항목은 임의로 확정하지 않고, 본문에 <mark data-confirm-id>로
  표시하고 confirm_items에 올린다 (합의사항 2-7, 2-14).
- 번역 결과가 용어표의 공식 영문명을 지키지 않았으면 'model_generated'로 올린다.
"""
import re
from datetime import datetime

from common.config import Settings, get_settings
from common.logging import get_logger
from common.models import ArticleStatus, CollectedArticle, ConfirmItem, Draft
from common.store import KST, Store
from glossary.buildings import CampusBuildings
from glossary.confirmed import ConfirmedTerms
from glossary.people import PEOPLE_PATH, PeopleDirectory, people_path
from glossary.matcher import (Glossary, Match, hint_lines, merge_matches, missing_official_names, source_url,
                              unique_terms)

from .base import BatchResult, Flag, TranslateError, make_batches
from .segments import BodyDoc, Segment, mark_in_text, plain_text

log = get_logger("translation")


class TranslationPipeline:
    def __init__(self, translator, proofreader=None, store: Store | None = None, glossary: Glossary | None = None,
                 settings: Settings | None = None, batch_chars: int = 5000, confirmed: ConfirmedTerms | None = None,
                 buildings: CampusBuildings | None = None, people: PeopleDirectory | None = None):
        self.settings = settings or get_settings()
        self.translator, self.proofreader = translator, proofreader
        self.store = store or Store(self.settings.db_path)
        self.glossary = glossary or Glossary()
        self.confirmed = confirmed or ConfirmedTerms(self.store, self.glossary)  # 담당자가 이전에 확인한 명칭
        self.buildings = buildings or CampusBuildings()  # 서강대 공식 홈페이지의 건물 영문명
        self.people = people or PeopleDirectory(people_path(self.settings.data_dir), fallback=PEOPLE_PATH)
        self.batch_chars = batch_chars

    # --- 실행 -------------------------------------------------
    def run(self, article: CollectedArticle, force: bool = False, progress=None, redo_proofread: bool = False) -> Draft:
        """progress(step)가 있으면 단계가 시작될 때 'translate' / 'proofread' / 'assemble'로 알려 준다."""
        progress = progress or (lambda step: None)
        aid = article.article_id
        doc = BodyDoc(article.body_html)
        segs = doc.segments
        ko_text = "\n".join([article.title_ko] + [plain_text(s.html) for s in segs])
        matches = merge_matches(self.glossary.find(ko_text), self.confirmed.find(ko_text), self.buildings.find(ko_text))
        hints = hint_lines(matches) + self.people.hints(ko_text)

        tr = None if force else self.store.get_stage(aid, "translate")
        redo_proof = force or redo_proofread  # redo_proofread: 1차 번역은 두고 교정만 다시
        if tr is None:
            progress("translate")
            tr = self._stage(aid, "translate", lambda: self._translate(article.title_ko, segs, hints))
            redo_proof = True  # 번역이 새로 나왔으면 이전 교정 결과는 쓸 수 없다
        final, proof_state, notices = tr, "skipped", []
        if self.proofreader:
            pr = None if redo_proof else self.store.get_stage(aid, "proofread")
            if pr is None:
                progress("proofread")
                try:
                    pr = self._stage(aid, "proofread", lambda: self._proofread(article.title_ko, tr, segs, hints))
                except TranslateError as e:
                    if e.kind != "bad_output":
                        raise  # 키·한도·네트워크 문제는 설정을 고쳐야 하므로 그대로 알린다
                    pr = None  # 교정 결과가 검사를 통과하지 못함 → 1차 번역으로 초안을 만들고 알린다
                    notices.append("교정 단계가 실패해 1차 번역만 반영되었습니다. 꼼꼼히 확인하시거나 '교정 다시'를 눌러 주세요. "
                                   f"(원인: {e})")
            if pr is not None:
                final, proof_state = pr, "done"
            else:
                proof_state = "failed"
        progress("assemble")
        draft = self._assemble(article, doc, final, matches, ko_text)
        draft = draft.model_copy(update={"proofread": proof_state, "notices": notices})
        self.store.save_stage(aid, "draft", draft.model_dump(mode="json"))
        row = self.store.get_article(aid)
        if row and row["status"] in (ArticleStatus.COLLECTED.value, ArticleStatus.DETAIL_FETCHED.value,
                                     ArticleStatus.TRANSLATED.value):
            self.store.set_status(aid, ArticleStatus.PROOFREAD.value if proof_state == "done"
                                  else ArticleStatus.TRANSLATED.value)
        return draft

    def _stage(self, aid: str, name: str, fn) -> dict:
        try:
            payload = fn()
        except TranslateError as e:
            self.store.save_stage(aid, name, error=f"{e.kind}: {e}")
            raise
        self.store.save_stage(aid, name, payload)
        return payload

    # --- 단계 -------------------------------------------------
    def _translate(self, title_ko: str, segs: list[Segment], hints: list[str]) -> dict:
        results = [self.translator.translate(title_ko, batch, hints)
                   for batch in make_batches(segs, self.batch_chars)]
        return _merge(results, getattr(self.translator, "model", ""))

    def _proofread(self, title_ko: str, tr: dict, segs: list[Segment], hints: list[str]) -> dict:
        flagged = tr["flagged"]
        results = []
        for batch in make_batches(segs, self.batch_chars):
            pairs = [(s, tr["segments"][s.id]) for s in batch]
            results.append(self.proofreader.proofread(title_ko, tr["title"], pairs, hints, flagged))
        return _merge(results, getattr(self.proofreader, "model", ""))

    # --- 초안 조립 ----------------------------------------------
    def _assemble(self, article: CollectedArticle, doc: BodyDoc, final: dict, matches: list[Match],
                  ko_text: str) -> Draft:
        flags = [Flag(**f) for f in final["flagged"]]
        items, mapping = self._confirm_items(flags, matches, ko_text)
        en_doc = BodyDoc(doc.render(final["segments"]))
        en_doc.mark_terms(mapping)
        body_en = en_doc.render({})
        title_en = final["title"]
        marked, hits = mark_in_text(title_en, mapping)
        if hits:
            title_en = marked  # 표시가 있을 때만 HTML

        plain_en = " ".join([final["title"], plain_text(body_en)])
        for m in missing_official_names(matches, plain_en):
            if not any(i.term_ko == m.ko for i in items):
                items.append(ConfirmItem(id=f"c{len(items) + 1}", term_ko=m.ko, reason="model_generated",
                                         candidates=[m.en], label=LABELS["model_generated"], source_url=source_url(m)))
        captions = en_doc.captions()
        photos = [p.model_copy(update={"caption_en": captions.get(p.photo_id) or None}) for p in article.photos]
        return Draft(article_id=article.article_id, title_ko=article.title_ko, title_en=title_en,
                     body_ko=article.body_html, body_en=body_en, photos=photos, confirm_items=items,
                     glossary_source=self.glossary.source_file, updated_at=datetime.now(KST))

    def _confirm_items(self, flags: list[Flag], matches: list[Match], ko_text: str):
        items: list[ConfirmItem] = []
        mapping: dict[str, str] = {}
        seen: set[str] = set()

        def add(term_ko, reason, candidates, tentative=None):
            cid = f"c{len(items) + 1}"
            items.append(ConfirmItem(id=cid, term_ko=term_ko, reason=reason, candidates=candidates, label=LABELS[reason]))
            if tentative:
                mapping[tentative] = cid
            seen.add(term_ko)

        for f in flags:
            if f.term_ko in seen or f.term_ko not in ko_text:  # 원문에 없는 용어는 모델의 착오
                continue
            if _covered_by_glossary(f.term_ko, matches):  # 예: '국어국문학과'는 용어표의 '국어국문학'
                continue
            if _is_known_place(f.term_ko, matches):  # 예: '마태오관 9층 리셉션홀'은 공식 건물명 '마태오관'이 있는 장소 표현
                continue
            if self.store.get_confirmed(f.term_ko):  # 담당자가 이미 확인한 명칭은 다시 묻지 않는다
                continue
            if _ANAPHORA.match(f.term_ko):  # '동 대학원'처럼 앞서 말한 것을 가리키는 표현은 이름이 아니다
                continue
            if _ROLE_OR_DEGREE.search(f.term_ko):  # 학위·과정·직책
                continue
            if _GENERIC_PLACE.match(f.term_ko):  # 일반 장소 단어
                continue
            entry = self.glossary.get(f.term_ko)
            if entry and not entry.get("ambiguous"):
                continue  # 용어표에 확정된 용어는 확인할 필요가 없다
            if entry:
                add(f.term_ko, "ambiguous", [entry["en"], *entry.get("alternatives", [])], f.tentative_en)
            else:
                add(f.term_ko, "not_in_glossary", [f.tentative_en], f.tentative_en)
        # 영문명이 둘 이상인 용어는 '서강대 조직을 가리킬 때만' 의미가 있다(서울대의 '동 대학원'은 해당 없음).
        # 모델이 보고하지 않았어도 바로 앞에 '본교', '서강대'가 붙은 경우는 서강대를 가리키는 것이 분명하므로 올린다.
        for m in unique_terms(matches):
            if m.ambiguous and m.ko not in seen and re.search(rf"(본교|서강대학교|서강대|서강)\s*{re.escape(m.ko)}", ko_text):
                add(m.ko, "ambiguous", [m.en, *m.alternatives])
        return items, mapping


# 직제기구표는 '국어국문학', '경영학'처럼 학과·학부 이름에서 끝말을 뺀 이름으로 적혀 있지만 기사에는 '국어국문학과',
# '경영학부'로 나온다. 이런 이름은 용어표에 있는 것으로 본다.
_UNIT_SUFFIXES = {"과", "학과", "부", "학부", "전공"}
_ANAPHORA = re.compile(r"^(동|해당|同)\s")
# 학위·과정·직책은 기관 이름이 아니다 (예: '석박통합과정', '총동문회장'은 직책이고 확인할 이름은 '총동문회')
_ROLE_OR_DEGREE = re.compile(r"(과정생|과정|학위|박사|석사|학사|교수|위원장|회장|총장|부총장|처장|팀장|단장|소장|학장|원장)$")

LABELS = {
    "not_in_glossary": "공식 영문명이 확실하지 않음 — 확인 필요",
    "ambiguous": "공식 영문명이 둘 이상 — 어느 것을 쓸지 확인 필요",
    "model_generated": "번역이 공식 영문명과 다름 — 공식 영문명으로 바꿀지 확인 필요",
}


def _covered_by_glossary(term_ko: str, matches: list[Match]) -> bool:
    return any(not m.ambiguous and term_ko.startswith(m.ko) and term_ko[len(m.ko):] in _UNIT_SUFFIXES for m in matches)


_PLACE_WORDS = ("층", "호", "홀", "강당", "실", "로비", "앞", "광장")
# '리셉션홀', '강당'처럼 방·장소의 종류를 가리키는 일반 단어는 이름이 아니다
_GENERIC_PLACE = re.compile(r"^(리셉션홀|리셉션 홀|대강당|강당|회의실|세미나실|로비|홀|광장|운동장|식당|카페|야외무대)$")


def _is_known_place(term_ko: str, matches: list[Match]) -> bool:
    """공식 건물명(출처가 있는 명칭)으로 시작하고 뒤에 층·호·홀 같은 장소 말이 붙은 표현인지."""
    for m in matches:
        if source_url(m) and term_ko == m.ko:
            return True
        if source_url(m) and term_ko.startswith(m.ko + " ") and len(term_ko) - len(m.ko) <= 16 \
                and any(w in term_ko[len(m.ko):] for w in _PLACE_WORDS):
            return True
    return False


def _merge(results: list[BatchResult], model: str) -> dict:
    segments: dict[str, str] = {}
    flagged: dict[str, str] = {}
    notes: list[str] = []
    for r in results:
        segments.update(r.segments)
        for f in r.flagged:
            flagged.setdefault(f.term_ko, f.tentative_en)
        notes += r.notes
    return {"title": results[0].title, "segments": segments,
            "flagged": [{"term_ko": k, "tentative_en": v} for k, v in flagged.items()],
            "notes": notes, "model": model}
