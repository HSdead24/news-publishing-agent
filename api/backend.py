"""엔드포인트가 부르는 실제 동작. 같은 모양의 두 가지 구현이 있다.

- LiveBackend  : 실제로 수집·번역·교정·게시한다.
- SampleBackend: ⚠ 샘플 모드. 아무것도 하지 않고 contracts/ 샘플을 돌려준다(담당자 웹앱 화면 개발용).
"""
import threading
import time
from collections import Counter
from datetime import date, datetime

from collector.parser import CONFIG_BY_BOARD
from common.config import ConfigError
from common.logging import get_logger
from common.models import ApprovedArticle, Board, Draft, PublishResult
from common.store import KST
from glossary.build import GlossaryError

from . import sample
from .errors import error_info
from .jobs import Job
from .services import Services

log = get_logger("api")

TRANSLATE_LABELS = {"collect": "기사를 가져오는 중", "translate": "번역 중 (Claude)",
                    "proofread": "교정 중 (ChatGPT)", "assemble": "초안을 만드는 중"}


class NotFound(LookupError):
    """없는 기사·초안 등. HTTP 404로 바뀐다."""


def translate_state(job: Job | None, status: str, saved_error: str | None = None) -> dict:
    """목록에 보여 줄 번역 작업 상태: queued | running | failed | None(그 밖)."""
    if job and job.status in ("queued", "running"):
        return {"translate_state": job.status, "translate_error": None}
    if status in ("collected", "detail_fetched"):  # 초안이 생긴 기사는 실패로 보이지 않게 한다
        error = saved_error or (job.message if job and job.status == "failed" else None)
        if error:
            return {"translate_state": "failed", "translate_error": error}
    return {"translate_state": None, "translate_error": None}


def publish_state(publishing: bool, publish: dict | None) -> dict:
    """화면이 브라우저의 임시 기록과 비교할 서버의 게시 상태: 진행 중인지, 마지막 시도의 버전과 결과."""
    latest = {"version": publish["payload"].get("version"), "status": publish["status"]} if publish else None
    return {"publishing": publishing, "publish": latest}


def progress_item(row: dict, job: Job | None, draft_at: str | None, publish: dict | None,
                  confirm_count: int | None, publishing: bool = False) -> dict | None:
    """'현재 진행상황'의 한 줄. 번역을 시작한 적이 없으면 None.

    state: queued | running | translate_failed | interrupted | review | publishing | publish_failed | publish_unknown | published
           (+ missing: attach_posts가 홈페이지에서 글이 사라진 게시 완료 기사를 바꾼다)
    publish: {"id", "status", "payload"} (가장 최근 게시 시도)
    """
    started = row.get("translate_started_at")
    status = row.get("status", "collected")
    if not (publishing or job or started or draft_at or publish or status in ("translated", "proofread", "published", "publish_failed")):
        return None
    result = (publish or {}).get("payload") or {}
    message = None
    if publishing:
        state = "publishing"
    elif job and job.status in ("queued", "running"):
        state, message = job.status, job.message
    elif publish:
        state = {"success": "published", "unknown": "publish_unknown"}.get(publish["status"], "publish_failed")
        message = result.get("error")
    elif draft_at or status in ("translated", "proofread"):
        state = "review"
    elif status in ("published", "publish_failed"):
        state = status
    else:
        message = row.get("translate_error") or (job.message if job and job.status == "failed" else None)
        state = "translate_failed" if message else "interrupted"  # interrupted: 서버가 꺼져 작업이 사라진 경우
    return {"article_id": row["article_id"], "url": row.get("url"), "board": row.get("board"),
            "published_date": row.get("published_date"), "title_ko": row.get("title_ko"),
            # 시각을 남기기 전에 번역한 기사는 초안·갱신 시각으로 대신한다
            "started_at": started or draft_at or row.get("updated_at"),
            "state": state, "message": message, "confirm_count": confirm_count,
            "post_url": result.get("post_url") if state == "published" else None,
            "publish_id": (publish or {}).get("id"), "post": None, **publish_state(publishing, publish)}


def attach_posts(items: list[dict], statuses: dict[str, dict]) -> list[dict]:
    """게시 완료 기사에 WordPress 확인 결과(post)를 붙이고, 글이 사라졌으면 state를 missing으로 바꾼다.
    웹앱 진행상황·플로팅 창이 이 판단을 그대로 써서 두 화면의 건수가 같아진다."""
    for item in items:
        post = statuses.get(item["article_id"]) if item["state"] == "published" else None
        if post:
            item["post"] = post
            if post["state"] == "missing":
                item["state"] = "missing"
    return items


def has_unseen(articles: list[dict], seen_at: str | None) -> bool:
    """담당자가 신규 기사 화면을 본 뒤에 발견한 기사가 있는가 (본 적이 없으면 기사가 있기만 하면 True)."""
    if not seen_at:
        return bool(articles)
    seen = datetime.fromisoformat(seen_at)
    return any(datetime.fromisoformat(a["first_seen_at"]) > seen for a in articles if a.get("first_seen_at"))


def check_acknowledgeable(publish: dict | None, publish_id: int) -> None:
    if not publish or publish["status"] != "success":
        raise ValueError("게시가 완료된 기사만 확인 완료할 수 있습니다.")
    if publish["id"] != publish_id:
        raise ValueError("그사이 게시 기록이 바뀌었습니다. 목록을 새로고침해 확인해 주세요.")


def mark_official_names(draft: Draft, svc: Services) -> Draft:
    """확인 항목 중 직제기구표에 있는 이름을 표시한다. 화면은 이 이름을 '확인된 명칭'에 저장하지 않는다.
    용어표는 바뀔 수 있어 초안에 저장하지 않고 내줄 때마다 확인한다."""
    try:
        items = [i.model_copy(update={"official_en": svc.confirmed.official_en(i.term_ko)}) for i in draft.confirm_items]
    except GlossaryError as e:  # 용어표가 손상돼도 초안은 볼 수 있어야 한다
        log.warning("공식 명칭 여부를 확인하지 못했습니다: %s", e)
        return draft
    return draft.model_copy(update={"confirm_items": items})


# ═════════════════════════════════════════════════════════════════════
class LiveBackend:
    mode = "live"
    POST_CHECK_SEC = 60  # 진행상황은 자주 불리므로 WordPress 확인 결과를 이 시간 동안 다시 쓴다

    def __init__(self, svc: Services):
        self.svc = svc
        self._post_cache: dict[str, tuple[int, float, dict]] = {}  # 기사 → (게시 이력 id, 확인 시각, 결과)
        self._post_cache_lock = threading.Lock()
        self._publishing: Counter[str] = Counter()  # 게시 요청을 처리 중인 기사 (서버 프로세스 하나 기준)
        self._publishing_lock = threading.Lock()

    def is_publishing(self, article_id: str) -> bool:
        with self._publishing_lock:
            return self._publishing[article_id] > 0

    def search(self, date_from: date, date_to: date, boards: list[Board] | None) -> list[dict]:
        found = self.svc.collector.search(date_from, date_to, boards)
        rows = {r["article_id"]: r for r in self.svc.store.list_articles()}
        counts = self.svc.store.draft_confirm_counts()
        publishes = self.svc.store.latest_publishes()
        out = []
        for a in found:
            d = a.model_dump(mode="json")
            row = rows.get(a.article_id, {})
            d["status"] = row.get("status", "collected")
            d["first_seen_at"] = row.get("first_seen_at")
            d["confirm_count"] = counts.get(a.article_id)  # 초안이 없으면 null
            d.update(translate_state(self.svc.jobs.latest("translate", a.article_id), d["status"],
                                     row.get("translate_error")))
            d.update(publish_state(self.is_publishing(a.article_id), publishes.get(a.article_id)))
            out.append(d)
        return out

    def article(self, article_id: str) -> dict:
        row = self.svc.store.get_article(article_id)
        if not row:
            raise NotFound(f"기사 {article_id}를 찾을 수 없습니다. 먼저 기간 검색으로 기사를 찾으세요.")
        latest = self.svc.store.latest_publish(article_id)
        job = self.svc.jobs.latest("translate", article_id)
        republishable = bool(latest) and self._approved(article_id, latest["payload"].get("version")) is not None
        return {"article_id": row["article_id"], "url": row["url"], "board": row["board"],
                "published_date": row["published_date"], "title_ko": row["title_ko"], "status": row["status"],
                "source": row["source"], "first_seen_at": row["first_seen_at"], "updated_at": row["updated_at"],
                "has_draft": self.svc.store.get_stage(article_id, "draft") is not None,
                "confirm_count": self.svc.store.draft_confirm_counts().get(article_id),
                "translate_job": job.public() if job else None,
                "last_publish": latest["payload"] if latest else None,
                "republishable": republishable,
                **publish_state(self.is_publishing(article_id), latest)}

    def start_translate(self, article_id: str, force: bool, skip_proofread: bool, scenario: str | None,
                        redo_proofread: bool = False) -> tuple[Job, bool]:
        svc = self.svc

        def run(progress):
            try:
                progress("collect", TRANSLATE_LABELS["collect"])
                article = svc.collector.fetch(article_id, force=force)
                svc.store.mark_translate_started(article_id, keep=True)  # 검색 없이 바로 요청한 기사
                pipeline = svc.pipeline_factory(skip_proofread)
                draft = pipeline.run(article, force=force, progress=lambda st: progress(st, TRANSLATE_LABELS[st]),
                                     redo_proofread=redo_proofread)
            except Exception as e:  # 서버를 다시 켜도 실패한 기사를 알 수 있게 담당자용 안내만 남긴다
                svc.store.set_translate_error(article_id, error_info(e)[1]["message"])
                raise
            return {"confirm_items": len(draft.confirm_items), "proofread": draft.proofread}

        # '교정 다시'는 처음 번역을 시작한 시각을 바꾸지 않는다
        return svc.jobs.submit("translate", article_id, run,
                               on_new=lambda: svc.store.mark_translate_started(article_id, keep=redo_proofread))

    def get_job(self, job_id: str) -> Job | None:
        return self.svc.jobs.get(job_id)

    def draft(self, article_id: str) -> Draft:
        payload = self.svc.store.get_stage(article_id, "draft")
        if payload is None:
            raise NotFound("아직 초안이 없습니다. 번역을 먼저 시작하세요.")
        return mark_official_names(Draft.model_validate(payload), self.svc)

    def publish(self, approved: ApprovedArticle, scenario: str | None) -> PublishResult:
        aid = approved.article_id
        self.svc.store.save_approved(aid, approved.version, approved.model_dump(mode="json"))
        with self._publishing_lock:
            self._publishing[aid] += 1
        try:
            return self.svc.publisher_factory().publish(approved)
        finally:
            with self._publishing_lock:
                self._publishing[aid] -= 1

    def _approved(self, article_id: str, version: int | None) -> dict | None:
        return self.svc.store.get_approved(article_id, version) if version else None

    def republish(self, article_id: str) -> PublishResult:
        """마지막으로 시도한 승인본을 그대로 다시 게시한다. 번역·교정은 다시 하지 않는다."""
        latest = self.svc.store.latest_publish(article_id)
        if not latest:
            raise NotFound("게시 기록이 없습니다.")
        approved = self._approved(article_id, latest["payload"].get("version"))
        if not approved:
            raise NotFound("서버에 저장된 승인본이 없습니다. 이 기사를 승인했던 브라우저에서 다시 게시해 주세요.")
        return self.publish(ApprovedArticle.model_validate(approved), None)

    def post_status(self, article_ids: list[str]) -> dict[str, dict]:
        """게시에 성공한 기사의 글이 WordPress에 남아 있는지 확인한다. 게시 기록이 없는 기사는 결과에서 빠진다."""
        latest = self.svc.store.latest_publishes()
        targets = {aid: latest[aid]["payload"] for aid in dict.fromkeys(article_ids)
                   if aid in latest and latest[aid]["status"] == "success" and not self.is_publishing(aid)}
        if not targets:
            return {}
        try:
            found = self.svc.publisher_factory().post_statuses({a: p["post_id"] for a, p in targets.items()})
        except ConfigError as e:
            log.warning("게시 상태를 확인하지 못했습니다: %s", e)
            found = {a: {"state": "unknown", "post_status": None} for a in targets}
        out = {a: {**found[a], "version": p["version"], "republishable": self._approved(a, p["version"]) is not None}
               for a, p in targets.items()}
        checked = time.monotonic()
        with self._post_cache_lock:  # 진행상황이 같은 결과를 다시 쓴다
            self._post_cache.update({a: (latest[a]["id"], checked, out[a]) for a in out})
        return out

    def _recent_post_status(self, publishes: dict[str, dict], article_ids: list[str]) -> dict[str, dict]:
        """POST_CHECK_SEC 안에 같은 게시 기록으로 확인한 결과는 다시 쓰고, 나머지만 WordPress에 묻는다."""
        now = time.monotonic()
        with self._post_cache_lock:
            cached = {a: self._post_cache.get(a) for a in article_ids}
        fresh = {a: c[2] for a, c in cached.items()
                 if c and c[0] == publishes[a]["id"] and now - c[1] < self.POST_CHECK_SEC}
        stale = [a for a in article_ids if a not in fresh]
        if stale:
            try:
                fresh.update(self.post_status(stale))
            except Exception as e:  # noqa: BLE001  WordPress 확인이 실패해도 진행상황은 보여야 한다
                log.warning("게시 상태를 확인하지 못했습니다: %s", e)
        return fresh

    def last_publish(self, article_id: str, version: int | None) -> PublishResult:
        row = self.svc.store.last_publish(article_id, version) if version else self.svc.store.latest_publish(article_id)
        if not row:
            raise NotFound("게시 기록이 없습니다.")
        return PublishResult.model_validate(row["payload"])

    # --- 진행상황 ----------------------------------------------
    def progress(self, check_posts: bool = True) -> list[dict]:
        """check_posts: 게시 완료 기사가 홈페이지에 남아 있는지 WordPress에 확인해 missing으로 바꾼다."""
        st = self.svc.store
        rows = st.list_articles()
        drafts, publishes, counts = st.draft_times(), st.latest_publishes(), st.draft_confirm_counts()
        out = []
        for row in rows:
            aid = row["article_id"]
            publish = publishes.get(aid)
            item = progress_item(row, self.svc.jobs.latest("translate", aid), drafts.get(aid), publish, counts.get(aid),
                                 self.is_publishing(aid))
            if not item or (item["state"] == "published" and publish
                            and row["acknowledged_publish_id"] == publish["id"]):
                continue
            out.append(item)
        published = [item["article_id"] for item in out if item["state"] == "published"]
        if check_posts and published:
            attach_posts(out, self._recent_post_status(publishes, published))
        return out

    def acknowledge(self, article_id: str, publish_id: int) -> dict:
        if not self.svc.store.get_article(article_id):
            raise NotFound(f"기사 {article_id}를 찾을 수 없습니다.")
        check_acknowledgeable(self.svc.store.latest_publish(article_id), publish_id)
        self.svc.store.acknowledge_publish(article_id, publish_id)
        return {"acknowledged": True, "article_id": article_id}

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

    def watch_seen_at(self) -> str | None:
        return self.svc.store.get_state("watch_seen_at")

    def mark_watch_seen(self) -> str:
        seen_at = datetime.now(KST).isoformat(timespec="seconds")
        self.svc.store.set_state("watch_seen_at", seen_at)
        return seen_at

    def watch_new(self, limit: int, today: bool = False) -> list[dict]:
        seen_on = datetime.now(KST).date() if today else None
        rows = self.svc.store.list_articles(status="collected", source="watch", limit=limit, seen_on=seen_on,
                                            unrequested=True)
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
                "new_articles": st.count_articles("collected", source="watch", unrequested=True),
                # 플로팅 창에서 열리는 '승인 대기' 목록과 같은 기준 (교정에 실패한 1차 번역 초안 포함)
                "review_pending": sum(item["state"] == "review" for item in self.progress(check_posts=False)),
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
        self._publish_ids: dict[str, int] = {}
        self._acknowledged: dict[str, int] = {}
        self._watch_found_at = datetime.now(KST).isoformat(timespec="seconds")  # 샘플 신규 기사를 발견한 시각
        self._watch_seen_at: str | None = None
        self._confirmed: dict[str, dict] = {
            "한국법학교수회": {"term_ko": "한국법학교수회", "en": "Korean Association of Law Professors", "article_id": "551968",
                          "note": None, "confirmed_at": "2026-12-02T10:00:00+09:00", "updated_at": "2026-12-02T10:00:00+09:00"}}
        self._lock = threading.Lock()

    def search(self, date_from, date_to, boards):
        wanted = {b.value for b in boards} if boards else None
        return [self._with_confirm(a)
                | translate_state(self.svc.jobs.latest("translate", a["article_id"]), a.get("status", "collected"))
                | publish_state(False, self._sample_publish(a["article_id"], a.get("status", "collected")))
                for a in sample.article_list()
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
                "last_publish": self._publishes.get(article_id),
                "republishable": article_id in self._publishes,
                **publish_state(False, self._sample_publish(article_id, item.get("status", "collected")))}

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
        return mark_official_names(Draft.model_validate(sample.draft(article_id)), self.svc)

    def publish(self, approved, scenario):
        scenario = scenario if scenario in sample.SAMPLE_PUBLISH_SCENARIOS else "success"
        r = sample.publish_result(approved.article_id, approved.version, scenario)
        with self._lock:
            self._publishes[approved.article_id] = r
            self._publish_ids[approved.article_id] = self._publish_ids.get(approved.article_id, 0) + 1
        return PublishResult.model_validate(r)

    def republish(self, article_id):
        previous = self._publishes.get(article_id)
        if not previous:
            raise NotFound("서버에 저장된 승인본이 없습니다. 이 기사를 승인했던 브라우저에서 다시 게시해 주세요.")
        return self.publish(ApprovedArticle(article_id=article_id, version=previous["version"], title="sample",
                                            body="<p>sample</p>"), None)

    def post_status(self, article_ids):
        """샘플 모드는 WordPress가 없어 게시한 글이 모두 남아 있는 것으로 답한다."""
        statuses = {a["article_id"]: a.get("status", "collected") for a in sample.article_list()}
        out = {}
        for aid in article_ids:
            publish = self._sample_publish(aid, statuses.get(aid, "collected"))
            if publish and publish["status"] == "success":
                out[aid] = {"state": "published", "post_status": "publish", "version": publish["payload"].get("version"),
                            "republishable": aid in self._publishes}
        return out

    def _sample_publish(self, article_id: str, status: str) -> dict | None:
        result = self._publishes.get(article_id)
        if result:
            return {"id": self._publish_ids[article_id], "status": result["status"], "payload": result}
        if status == "published":  # 처음부터 게시된 것으로 보여 주는 샘플 기사
            return {"id": 0, "status": "success", "payload": {"version": 1}}
        return None

    def progress(self):
        out = []
        for a in sample.article_list():
            aid = a["article_id"]
            job = self.svc.jobs.latest("translate", aid)
            draft = aid in self._drafts or a["status"] in ("proofread", "translated")
            publish = self._sample_publish(aid, a["status"])
            count = len(sample.draft(aid)["confirm_items"]) if draft else a.get("confirm_count")
            item = progress_item({**a, "status": "collected" if a["status"] == "published" else a["status"]}, job,
                                 f"{a['published_date']}T09:00:00+09:00" if draft else None, publish, count)
            if not item or (item["state"] == "published" and self._acknowledged.get(aid) == publish["id"]):
                continue
            out.append({**item, "started_at": job.created_at if job else item["started_at"]
                        or f"{a['published_date']}T09:00:00+09:00"})
        return attach_posts(out, self.post_status([i["article_id"] for i in out if i["state"] == "published"]))

    def acknowledge(self, article_id, publish_id):
        item = next((a for a in sample.article_list() if a["article_id"] == article_id), None)
        if not item:
            raise NotFound(f"기사 {article_id}를 찾을 수 없습니다.")
        check_acknowledgeable(self._sample_publish(article_id, item["status"]), publish_id)
        with self._lock:
            self._acknowledged[article_id] = publish_id
        return {"acknowledged": True, "article_id": article_id}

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

    def watch_seen_at(self):
        return self._watch_seen_at

    def mark_watch_seen(self):
        self._watch_seen_at = datetime.now(KST).isoformat(timespec="seconds")
        return self._watch_seen_at

    def watch_new(self, limit, today=False):
        return [{k: a[k] for k in ("article_id", "url", "board", "published_date", "title_ko")}
                | {"first_seen_at": self._watch_found_at, "status": "collected"} for a in sample.article_list()[:2]][:limit]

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
