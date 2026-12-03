"""엔드포인트가 부르는 실제 동작. 같은 모양의 두 가지 구현이 있다.

- LiveBackend  : 실제로 수집·번역·교정·게시한다.
- SampleBackend: ⚠ 샘플 모드. 아무것도 하지 않고 contracts/ 샘플을 돌려준다(담당자 웹앱 화면 개발용).
"""
import threading
import time
from datetime import date, datetime

from collector.parser import CONFIG_BY_BOARD
from common.logging import get_logger
from common.models import ApprovedArticle, Board, Draft, PublishResult
from common.store import KST
from glossary.build import GlossaryError

from . import sample
from .jobs import Job
from .services import Services

log = get_logger("api")

TRANSLATE_LABELS = {"collect": "기사를 가져오는 중", "translate": "번역 중 (Claude)",
                    "proofread": "교정 중 (ChatGPT)", "assemble": "초안을 만드는 중"}


class NotFound(LookupError):
    """없는 기사·초안 등. HTTP 404로 바뀐다."""


# ═════════════════════════════════════════════════════════════════════
class LiveBackend:
    mode = "live"

    def __init__(self, svc: Services):
        self.svc = svc

    def search(self, date_from: date, date_to: date, boards: list[Board] | None) -> list[dict]:
        found = self.svc.collector.search(date_from, date_to, boards)
        rows = {r["article_id"]: r for r in self.svc.store.list_articles()}
        counts = self.svc.store.draft_confirm_counts()
        out = []
        for a in found:
            d = a.model_dump(mode="json")
            row = rows.get(a.article_id, {})
            d["status"] = row.get("status", "collected")
            d["first_seen_at"] = row.get("first_seen_at")
            d["confirm_count"] = counts.get(a.article_id)  # 초안이 없으면 null
            out.append(d)
        return out

    def article(self, article_id: str) -> dict:
        row = self.svc.store.get_article(article_id)
        if not row:
            raise NotFound(f"기사 {article_id}를 찾을 수 없습니다. 먼저 기간 검색으로 기사를 찾으세요.")
        latest = self.svc.store.latest_publish(article_id)
        job = self.svc.jobs.latest("translate", article_id)
        return {"article_id": row["article_id"], "url": row["url"], "board": row["board"],
                "published_date": row["published_date"], "title_ko": row["title_ko"], "status": row["status"],
                "source": row["source"], "first_seen_at": row["first_seen_at"], "updated_at": row["updated_at"],
                "has_draft": self.svc.store.get_stage(article_id, "draft") is not None,
                "confirm_count": self.svc.store.draft_confirm_counts().get(article_id),
                "translate_job": job.public() if job else None,
                "last_publish": latest["payload"] if latest else None}

    def start_translate(self, article_id: str, force: bool, skip_proofread: bool, scenario: str | None,
                        redo_proofread: bool = False) -> tuple[Job, bool]:
        svc = self.svc

        def run(progress):
            progress("collect", TRANSLATE_LABELS["collect"])
            article = svc.collector.fetch(article_id, force=force)
            pipeline = svc.pipeline_factory(skip_proofread)
            draft = pipeline.run(article, force=force, progress=lambda st: progress(st, TRANSLATE_LABELS[st]),
                                 redo_proofread=redo_proofread)
            return {"confirm_items": len(draft.confirm_items), "proofread": draft.proofread}

        return svc.jobs.submit("translate", article_id, run)

    def get_job(self, job_id: str) -> Job | None:
        return self.svc.jobs.get(job_id)

    def draft(self, article_id: str) -> Draft:
        payload = self.svc.store.get_stage(article_id, "draft")
        if payload is None:
            raise NotFound("아직 초안이 없습니다. 번역을 먼저 시작하세요.")
        return Draft.model_validate(payload)

    def publish(self, approved: ApprovedArticle, scenario: str | None) -> PublishResult:
        return self.svc.publisher_factory().publish(approved)

    def last_publish(self, article_id: str, version: int | None) -> PublishResult:
        row = self.svc.store.last_publish(article_id, version) if version else self.svc.store.latest_publish(article_id)
        if not row:
            raise NotFound("게시 기록이 없습니다.")
        return PublishResult.model_validate(row["payload"])

    # --- 정기 감시·집계 ----------------------------------------
    def watch_status(self) -> dict:
        out = {}
        for b in CONFIG_BY_BOARD:
            w = self.svc.store.get_watch(b.value) or {}
            last = self.svc.last_watch.get(b.value, {})
            out[b.value] = {"baseline_at": w.get("baseline_at"), "last_success_at": w.get("last_success_at"),
                            "last_checked_at": last.get("checked_at"), "last_error": last.get("error")}
        return {"enabled": self.svc.settings.watch_enabled, "interval_sec": self.svc.settings.watch_interval_sec,
                "boards": out}

    def watch_new(self, limit: int, today: bool = False) -> list[dict]:
        seen_on = datetime.now(KST).date() if today else None
        rows = self.svc.store.list_articles(status="collected", source="watch", limit=limit, seen_on=seen_on)
        return [{"article_id": r["article_id"], "url": r["url"], "board": r["board"],
                 "published_date": r["published_date"], "title_ko": r["title_ko"],
                 "first_seen_at": r["first_seen_at"], "status": r["status"]} for r in rows]

    def watch_run(self) -> dict:
        return self.svc.run_watch_once()

    def stats(self) -> dict:
        today = datetime.now(KST).date().isoformat()
        st = self.svc.store
        counts = st.draft_confirm_counts()
        waiting = [r["article_id"] for r in st.list_articles() if r["status"] in ("translated", "proofread")]
        with_items = [counts[a] for a in waiting if counts.get(a, 0) > 0]
        return {"date": today,
                "new_articles": st.count_articles("collected", source="watch"),
                "review_pending": st.count_articles("proofread"),
                "needs_confirmation": len(with_items),           # 담당자 확인이 필요한 항목이 있는 기사 수
                "confirm_items_total": sum(with_items),           # 그 기사들의 확인 항목 총 개수
                "published_today": st.published_on(today),
                "publish_failed": st.count_articles("publish_failed")}

    # --- 담당자가 확인한 명칭 -----------------------------------
    def confirmed_list(self) -> list[dict]:
        return self.svc.confirmed.list()

    def confirmed_save(self, term_ko: str, en: str, article_id: str | None, note: str | None) -> dict:
        return self.svc.confirmed.save(term_ko, en, article_id, note)

    def confirmed_delete(self, term_ko: str) -> dict:
        if not self.svc.confirmed.delete(term_ko):
            raise NotFound(f"확인된 명칭 목록에 '{term_ko}'가 없습니다.")
        return {"deleted": True, "term_ko": term_ko.strip()}

    # --- 용어표 ------------------------------------------------
    def glossary_current(self) -> dict:
        return self.svc.glossary.current()

    def glossary_preview(self, content: bytes, filename: str) -> dict:
        return self.svc.glossary.preview(content, filename)

    def glossary_apply(self, upload_id: str, filename: str | None) -> dict:
        return self.svc.glossary.apply(upload_id, filename)

    def glossary_history(self) -> list[dict]:
        return self.svc.glossary.history()

    def glossary_rollback(self, history_id: str) -> dict:
        return self.svc.glossary.rollback(history_id)


# ═════════════════════════════════════════════════════════════════════
class SampleBackend:
    """⚠ 샘플 모드. 실제 수집·번역·게시를 하지 않는다."""
    mode = "sample"

    def __init__(self, svc: Services):
        self.svc = svc
        self._drafts: set[str] = {"551968"}      # 번역을 이미 마친 것으로 보이는 기사
        self._publishes: dict[str, dict] = {}
        self._confirmed: dict[str, dict] = {
            "한국법학교수회": {"term_ko": "한국법학교수회", "en": "Korean Association of Law Professors", "article_id": "551968",
                          "note": None, "confirmed_at": "2026-12-02T10:00:00+09:00", "updated_at": "2026-12-02T10:00:00+09:00"}}
        self._lock = threading.Lock()

    def search(self, date_from, date_to, boards):
        wanted = {b.value for b in boards} if boards else None
        return [self._with_confirm(a) for a in sample.article_list()
                if date_from.isoformat() <= a["published_date"] <= date_to.isoformat()
                and (wanted is None or a["board"] in wanted)]

    def _with_confirm(self, item: dict) -> dict:
        """샘플 번역을 마친 기사는 초안의 확인 항목 개수를 목록에도 보여 준다."""
        if item["article_id"] in self._drafts:
            return {**item, "confirm_count": len(sample.draft(item["article_id"])["confirm_items"])}
        return item

    def article(self, article_id):
        item = next((a for a in sample.article_list() if a["article_id"] == article_id), None)
        if not item:
            raise NotFound(f"기사 {article_id}를 찾을 수 없습니다. (샘플 모드: 샘플 기사 {', '.join(a['article_id'] for a in sample.article_list())})")
        job = self.svc.jobs.latest("translate", article_id)
        item = self._with_confirm(item)
        return {**item, "source": "search", "updated_at": None, "has_draft": article_id in self._drafts,
                "translate_job": job.public() if job else None,
                "last_publish": self._publishes.get(article_id)}

    def start_translate(self, article_id, force, skip_proofread, scenario, redo_proofread=False):
        step = self.svc.settings.sample_step_seconds

        def run(progress):
            for key in ("collect", "translate", "proofread", "assemble"):
                progress(key, TRANSLATE_LABELS[key])
                time.sleep(step)
                if scenario == "fail" and key == "translate":
                    from translation.base import TranslateError
                    raise TranslateError("rate_limit", "(샘플) Claude 사용 한도를 넘었습니다. 잠시 뒤 다시 시도하세요.")
            with self._lock:
                self._drafts.add(article_id)
            return {"confirm_items": len(sample.draft(article_id)["confirm_items"])}

        return self.svc.jobs.submit("translate", article_id, run)

    def get_job(self, job_id):
        return self.svc.jobs.get(job_id)

    def draft(self, article_id):
        if article_id not in self._drafts:
            raise NotFound("아직 초안이 없습니다. 번역을 먼저 시작하세요. (샘플 모드: 551968은 처음부터 초안이 있음)")
        return Draft.model_validate(sample.draft(article_id))

    def publish(self, approved, scenario):
        scenario = scenario if scenario in sample.SAMPLE_PUBLISH_SCENARIOS else "success"
        r = sample.publish_result(approved.article_id, approved.version, scenario)
        with self._lock:
            self._publishes[approved.article_id] = r
        return PublishResult.model_validate(r)

    def last_publish(self, article_id, version):
        r = self._publishes.get(article_id)
        if not r:
            raise NotFound("게시 기록이 없습니다.")
        return PublishResult.model_validate(r)

    def watch_status(self):
        now = datetime.now(KST).isoformat(timespec="seconds")
        boards = {b.value: {"baseline_at": now, "last_success_at": now, "last_checked_at": now, "last_error": None}
                  for b in CONFIG_BY_BOARD}
        return {"enabled": True, "interval_sec": 600, "boards": boards}

    def watch_new(self, limit, today=False):
        now = datetime.now(KST).isoformat(timespec="seconds")
        return [{k: a[k] for k in ("article_id", "url", "board", "published_date", "title_ko")}
                | {"first_seen_at": now, "status": "collected"} for a in sample.article_list()[:2]][:limit]

    def watch_run(self):
        return {b.value: {"new": [], "error": None} for b in CONFIG_BY_BOARD}

    def stats(self):
        return sample.stats(datetime.now(KST).date())

    def confirmed_list(self):
        return list(self._confirmed.values())

    def confirmed_save(self, term_ko, en, article_id, note):
        term_ko, en = (term_ko or "").strip(), (en or "").strip()
        if not term_ko or not en:
            raise ValueError("한글 명칭과 영문명을 모두 입력하세요.")
        with self._lock:
            old = self._confirmed.get(term_ko)
            now = datetime.now(KST).isoformat(timespec="seconds")
            self._confirmed[term_ko] = {"term_ko": term_ko, "en": en, "article_id": article_id, "note": note,
                                        "confirmed_at": old["confirmed_at"] if old else now, "updated_at": now}
        return {"saved": True, "created": old is None, "term_ko": term_ko, "en": en,
                "previous_en": old["en"] if old and old["en"] != en else None}

    def confirmed_delete(self, term_ko):
        with self._lock:
            if self._confirmed.pop((term_ko or "").strip(), None) is None:
                raise NotFound(f"확인된 명칭 목록에 '{term_ko}'가 없습니다.")
        return {"deleted": True, "term_ko": term_ko.strip()}

    def glossary_current(self):
        return self.svc.glossary.current()  # 현재 용어표는 실제 값을 보여 준다

    def glossary_preview(self, content, filename):
        if not content:
            raise GlossaryError("빈 파일입니다.")
        return {**sample.glossary_preview(), "filename": filename}

    def glossary_apply(self, upload_id, filename):
        return {"applied": True, "entries": 259, "previous_entries": 257, "history_id": "20261203-120000",
                "source_file": filename or "직제기구표_20270301.xlsx"}

    def glossary_history(self):
        return [{"history_id": "20261203-120000", "source_file": "직제기구표_20261007.xlsx",
                 "generated_at": "2026-12-03T00:00:00+09:00", "entries": 257}]

    def glossary_rollback(self, history_id):
        return {"rolled_back": True, "entries": 257, "source_file": "직제기구표_20261007.xlsx",
                "saved_previous_as": "20261203-120100"}
