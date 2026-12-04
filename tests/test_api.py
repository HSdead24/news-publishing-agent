import json
import shutil
import sqlite3
import threading
import time
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from io import BytesIO
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from openpyxl import Workbook

from api.jobs import JobManager
from api.main import create_app
from api.services import Services
from collector.client import SogangClient
from collector.service import CollectorService
from collector.watcher import Watcher
from common.config import ConfigError, get_settings
from common.models import Draft, PublishResult
from common.store import Store
from glossary.manager import GlossaryManager
from glossary.matcher import Glossary
from glossary.people_manager import HEADERS
from publisher.client import WordPressClient
from publisher.service import Publisher
from tests.test_collector_service import FakeSite
from tests.test_publisher import FakeWP, make_article
from tests.test_translation import FakeProof, FakeTranslator
from translation.pipeline import TranslationPipeline

ROOT = Path(__file__).resolve().parent.parent
KST = timezone(timedelta(hours=9))


def wait_job(client, job_id, timeout=5):
    end = time.time() + timeout
    while time.time() < end:
        j = client.get(f"/jobs/{job_id}").json()
        if j["status"] in ("succeeded", "failed"):
            return j
        time.sleep(0.02)
    raise AssertionError("작업이 끝나지 않았습니다")


# ═══ 샘플 모드 ═════════════════════════════════════════════════════
@pytest.fixture
def sample_client(tmp_path):
    s = replace(get_settings(), api_mode="sample", watch_enabled=False, data_dir=tmp_path, sample_step_seconds=0)
    with TestClient(create_app(settings=s)) as c:
        yield c


def test_sample_mode_is_marked_on_every_response(sample_client):
    for path in ("/health", "/articles/551968", "/stats/today", "/nope"):
        r = sample_client.get(path, params={"from": "2026-12-01", "to": "2026-12-02"})
        assert r.headers["x-gy-mode"] == "sample"
        assert "SAMPLE MODE" in r.headers["x-gy-sample-warning"]
    h = sample_client.get("/health").json()
    assert h["mode"] == "sample" and "샘플 모드" in h["warning"]
    assert "샘플 모드" in sample_client.get("/openapi.json").json()["info"]["description"]


def test_invalid_mode_is_refused(tmp_path):
    with pytest.raises(ValueError, match="API_MODE"):
        create_app(settings=replace(get_settings(), api_mode="demo", data_dir=tmp_path))


def _people_upload(client, rows):
    book = Workbook()
    book.active.append(HEADERS)
    for row in rows:
        book.active.append(row)
    content = BytesIO()
    book.save(content)
    book.close()
    return client.post("/people/preview", files={"file": ("인명.xlsx", content.getvalue())})


def test_people_preview_replaces_active_table_persistently(tmp_path):
    settings = replace(get_settings(), api_mode="live", watch_enabled=False, data_dir=tmp_path)
    source = "https://example.org/names"
    rows = [("홍길동", "Hong Gil-dong", "교수", source), ("홍길동", "Hong Kil-dong", "총장", source)]
    with TestClient(create_app(settings=settings)) as client:
        original = client.get("/people").json()
        assert original["entries"] > 0
        duplicate = _people_upload(client, [rows[0], rows[0]])
        assert duplicate.status_code == 422 and "중복" in duplicate.json()["error"]["message"]
        first = _people_upload(client, rows).json()
        preview = _people_upload(client, rows).json()
        assert client.get("/people").json() == original
        assert len(preview["added"]) == 2 and preview["removed"] == original["items"]
        assert client.post("/people/apply", json={"upload_id": first["upload_id"]}).status_code == 422
        result = client.post("/people/apply", json={"upload_id": preview["upload_id"]}).json()
        assert result["source_file"] == "인명.xlsx" and result["entries"] == 2
    with TestClient(create_app(settings=settings)) as client:
        assert client.get("/people").json() == result
        assert client.post("/people/apply", json={"upload_id": preview["upload_id"]}).json() == result
        names = TranslationPipeline(FakeTranslator(), settings=settings).people
        text = "홍길동 총장과 홍길동 교수는 참석했다. 홍길동 연구원은 불참했다."
        assert [entry.en for entry in names.find(text)] == ["Hong Kil-dong", "Hong Gil-dong"]
        assert names.find("심종혁 총장은 참석했다.") == []
        assert len(names.hints(text)) == 2
    with TestClient(create_app(settings=replace(settings, api_mode="sample"))) as client:
        assert client.get("/people").json() == original


def test_sample_article_list_filters_by_date_and_board(sample_client):
    r = sample_client.get("/articles", params={"from": "2026-12-01", "to": "2026-12-01"}).json()
    assert r["count"] == 2 and all(a["published_date"] == "2026-12-01" for a in r["articles"])
    assert {a["status"] for a in r["articles"]} == {"proofread", "published"}
    r = sample_client.get("/articles", params={"from": "2026-12-01", "to": "2026-12-02", "board": "people"}).json()
    assert r["count"] == 0


def test_sample_translate_job_flow_and_draft(sample_client):
    assert sample_client.get("/articles/551975/draft").status_code == 404  # 아직 초안 없음
    r = sample_client.post("/articles/551975/translate")
    assert r.status_code == 202
    job = wait_job(sample_client, r.json()["job_id"])
    assert job["status"] == "succeeded" and job["step"] == "done"
    d = Draft.model_validate(sample_client.get("/articles/551975/draft").json())
    assert d.article_id == "551975" and d.confirm_items  # 이 기사는 확인 항목이 있는 초안
    assert sample_client.get("/articles/551975").json()["has_draft"] is True
    ok = Draft.model_validate(sample_client.get("/articles/551968/draft").json())
    assert ok.confirm_items == []


def test_sample_translate_failure_scenario(sample_client):
    r = sample_client.post("/articles/551975/translate", headers={"X-Sample-Scenario": "fail"})
    job = wait_job(sample_client, r.json()["job_id"])
    assert job["status"] == "failed" and job["error"]["kind"] == "translate_rate_limit"
    assert "한도" in job["error"]["message"]


@pytest.mark.parametrize("scenario,status,stage", [(None, "success", None), ("photo_only_fail", "failed", "create_post"),
                                                   ("unknown", "unknown", "create_post")])
def test_sample_publish_scenarios(sample_client, scenario, status, stage):
    body = json.loads((ROOT / "contracts" / "approved.sample.json").read_text(encoding="utf-8"))
    body.pop("_note")
    r = sample_client.post("/articles/551968/publish", json=body, headers={"X-Sample-Scenario": scenario} if scenario else {})
    assert r.status_code == 200
    res = PublishResult.model_validate(r.json())
    assert res.status.value == status and res.failed_stage == stage and res.article_id == "551968"
    assert sample_client.get("/articles/551968/publish-result").json()["status"] == status


def test_sample_misc_endpoints_match_contract_shapes(sample_client):
    s = sample_client.get("/stats/today").json()
    assert set(s) == {"date", "new_articles", "review_pending", "needs_confirmation", "confirm_items_total",
                      "published_today", "publish_failed"}
    assert sample_client.get("/watch/new").json()["count"] == 2
    assert sample_client.get("/watch/new").json()["has_unseen"] is True
    sample_client.post("/watch/seen")
    assert sample_client.get("/watch/new").json()["has_unseen"] is False
    assert set(sample_client.get("/watch/status").json()["boards"]) == {"news", "people", "research"}
    p = sample_client.post("/glossary/preview", files={"file": ("x.xlsx", b"abc")}).json()
    assert p["added"] and p["changed"] and p["removed"] and p["ambiguous"]
    assert sample_client.post("/glossary/apply", json={"upload_id": p["upload_id"]}).json()["applied"] is True
    assert sample_client.get("/glossary/history").json()["history"]


def test_error_format_is_uniform(sample_client):
    e = sample_client.get("/articles/999999").json()["error"]
    assert e["kind"] == "not_found" and "기사" in e["message"]
    e = sample_client.get("/articles", params={"from": "bad", "to": "2026-12-01"})
    assert e.status_code == 422 and e.json()["error"]["kind"] == "validation" and "from" in e.json()["error"]["message"]
    body = json.loads((ROOT / "contracts" / "approved.sample.json").read_text(encoding="utf-8"))
    body.pop("_note")
    r = sample_client.post("/articles/111/publish", json=body)  # 주소와 본문의 기사 번호가 다름
    assert r.status_code == 422 and "article_id" in r.json()["error"]["message"]
    assert sample_client.get("/jobs/nope").json()["error"]["kind"] == "not_found"


def test_cors_allows_local_web_app_and_electron_only(sample_client):
    def pre(origin):
        return sample_client.options("/health", headers={"Origin": origin, "Access-Control-Request-Method": "GET"})

    assert pre("http://localhost:3000").headers.get("access-control-allow-origin") == "http://localhost:3000"
    assert pre("null").headers.get("access-control-allow-origin") == "null"  # Electron(file://)
    assert pre("https://evil.example.com").headers.get("access-control-allow-origin") is None


# ═══ 실제(live) 모드: 가짜 외부 서버를 붙여 전체 흐름 검증 ═══════════════
_GLOSSARY = Glossary()


def _with_official_names(seg):
    """가짜 번역기: 문단에 용어표 단어가 있으면 공식 영문명을 그대로 써 준다(실제 모델이 해야 하는 일)."""
    from translation.segments import plain_text
    return f"EN[{seg.id}] " + " ".join(m.en for m in _GLOSSARY.find(plain_text(seg.html)))


class Live:
    def __init__(self, tmp_path):
        self.tmp = tmp_path
        self.settings = replace(get_settings(), api_mode="live", watch_enabled=False, data_dir=tmp_path,
                                request_interval=0)
        self.site, self.wp = FakeSite(), FakeWP()
        self.store = Store(tmp_path / "t.db")
        client = SogangClient(self.settings, transport=httpx.MockTransport(self.site), sleep=lambda s: None)
        self.now = datetime(2026, 12, 2, 12, 0, tzinfo=KST)
        gdir = tmp_path / "glossary"
        gdir.mkdir()
        shutil.copyfile(ROOT / "glossary" / "glossary.json", gdir / "glossary.json")
        self.translator, self.proof = FakeTranslator(fn=_with_official_names), FakeProof()
        self.pipeline_error = None
        wp_client = WordPressClient("http://wp.test", "u", "p", transport=httpx.MockTransport(self.wp))

        def pipeline_factory(skip):
            if self.pipeline_error:
                raise self.pipeline_error
            return TranslationPipeline(self.translator, None if skip else self.proof, self.store,
                                       Glossary(gdir / "glossary.json"), self.settings)

        self.svc = Services(
            settings=self.settings, store=self.store, collector=CollectorService(client, self.store, self.settings),
            watcher=Watcher(client, self.store, self.settings, clock=lambda: self.now),
            glossary=GlossaryManager(self.settings, gdir), jobs=JobManager(),
            pipeline_factory=pipeline_factory,
            publisher_factory=lambda: Publisher(wp_client, self.store, self.settings))


@pytest.fixture
def live(tmp_path):
    l = Live(tmp_path)
    with TestClient(create_app(services=l.svc)) as c:
        l.client = c
        yield l


def test_live_mode_is_marked_live(live):
    r = live.client.get("/health")
    assert r.headers["x-gy-mode"] == "live" and r.json()["mode"] == "live" and r.json()["warning"] is None
    assert "x-gy-sample-warning" not in r.headers
    assert r.json()["glossary"]["entries"] == 257


def test_live_search_returns_all_boards_with_status(live):
    live.site.add(551959, "20261201111619", 143, "뉴스 기사")
    live.site.add(551968, "20261201163226", 610, "피플 기사")
    r = live.client.get("/articles", params={"from": "2026-12-01", "to": "2026-12-02"}).json()
    assert [(a["article_id"], a["board"], a["status"]) for a in r["articles"]] == \
        [("551968", "people", "collected"), ("551959", "news", "collected")]


def test_live_site_failure_is_reported_as_502_with_readable_message(live):
    live.site.fail_boards = {143, 610, 58}
    r = live.client.get("/articles", params={"from": "2026-12-01", "to": "2026-12-02"})
    assert r.status_code == 502 and r.json()["error"]["kind"] == "collect_http"
    r = live.client.get("/articles", params={"from": "2026-12-02", "to": "2026-12-01"})
    assert r.status_code == 422 and "시작일" in r.json()["error"]["message"]
    r = live.client.get("/articles", params={"from": "2026-10-01", "to": "2026-12-01"})
    assert r.status_code == 422 and "31일" in r.json()["error"]["message"]


def test_live_translate_then_draft_then_publish_then_stats(live):
    live.site.add(551959, "20261201111619", 143, "뉴스 기사")
    live.client.get("/articles", params={"from": "2026-12-01", "to": "2026-12-02"})
    job = wait_job(live.client, live.client.post("/articles/551959/translate").json()["job_id"])
    assert job["status"] == "succeeded", job
    d = Draft.model_validate(live.client.get("/articles/551959/draft").json())
    assert d.title_en == "EN title" and d.body_en.count("<figure") == 2
    st = live.client.get("/articles/551959").json()
    assert st["status"] == "proofread" and st["has_draft"] and st["translate_job"]["status"] == "succeeded"
    assert live.client.get("/stats/today").json()["review_pending"] == 1

    approved = make_article(live.tmp, title="Approved Title")
    approved.article_id = "551959"
    body = approved.model_dump(mode="json")
    r = live.client.post("/articles/551959/publish", json=body)
    res = PublishResult.model_validate(r.json())
    assert r.status_code == 200 and res.status.value == "success" and len(live.wp.posts) == 1
    again = live.client.post("/articles/551959/publish", json=body).json()  # 재시도 = 같은 요청
    assert again["post_id"] == res.post_id and len(live.wp.posts) == 1
    s = live.client.get("/stats/today").json()
    assert s["published_today"] == 1 and s["review_pending"] == 0 and s["publish_failed"] == 0
    assert live.client.get("/articles/551959/publish-result").json()["post_id"] == res.post_id


def test_live_publish_failure_is_200_with_status_and_counts_as_failed(live):
    live.site.add(551959, "20261201111619", 143)
    live.client.get("/articles", params={"from": "2026-12-01", "to": "2026-12-02"})
    live.wp.create_mode = "http500"
    approved = make_article(live.tmp)
    approved.article_id = "551959"
    r = live.client.post("/articles/551959/publish", json=approved.model_dump(mode="json"))
    assert r.status_code == 200 and r.json()["status"] == "failed" and r.json()["failed_stage"] == "create_post"
    assert live.client.get("/stats/today").json()["publish_failed"] == 1


def test_live_translate_without_keys_fails_the_job_with_instructions(live):
    live.site.add(551959, "20261201111619", 143)
    live.pipeline_error = ConfigError("필수 설정이 비어 있습니다.\n- ANTHROPIC_API_KEY: Claude API 키입니다.")
    job = wait_job(live.client, live.client.post("/articles/551959/translate").json()["job_id"])
    assert job["status"] == "failed" and job["error"]["kind"] == "config" and "ANTHROPIC_API_KEY" in job["error"]["message"]


def test_watch_today_filters_by_kst_discovery_before_applying_limit(live, monkeypatch):
    class FixedDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 3, 16, 0, tzinfo=KST).astimezone(tz)

    monkeypatch.setattr("api.backend.datetime", FixedDateTime)
    for article_id, found_at in (
        ("91", "2026-12-02T23:59:59+09:00"),
        ("89", "2026-12-03T00:00:00+09:00"),
        ("90", "2026-12-03T23:59:59+09:00"),
        ("88", "2026-12-04T00:00:00+09:00"),
    ):
        monkeypatch.setattr("common.store.now_kst", lambda found_at=found_at: found_at)
        live.store.upsert_article(article_id, "https://example.org/article", "news", "2026-12-02", article_id,
                                  source="watch")

    def find_ids(**params):
        response = live.client.get("/watch/new", params=params)
        assert response.status_code == 200
        return [article["article_id"] for article in response.json()["articles"]]

    assert find_ids() == ["91", "90", "89", "88"]
    assert find_ids(today=True) == ["90", "89"]
    assert find_ids(today=True, limit=1) == ["90"]


def test_live_watch_flow_and_counters(live):
    live.site.add(1, "20261201100000", 143)
    assert live.client.post("/watch/run").json()["news"]["new"] == []  # 최초 실행: 이전 글은 신규 아님
    live.site.add(2, "20261202130000", 143, "새 글")
    live.now = datetime(2026, 12, 2, 13, 10, tzinfo=KST)
    r = live.client.post("/watch/run").json()
    assert [a["article_id"] for a in r["news"]["new"]] == ["2"]
    assert [a["article_id"] for a in live.client.get("/watch/new").json()["articles"]] == ["2"]
    assert live.client.get("/stats/today").json()["new_articles"] == 1
    assert live.client.get("/watch/status").json()["boards"]["news"]["last_error"] is None


def test_new_articles_are_unseen_until_the_watch_page_is_opened(live):
    def watch():
        return live.client.get("/watch/new", params={"today": True}).json()

    assert watch()["has_unseen"] is False and watch()["seen_at"] is None   # 기사가 없으면 없음
    live.store.upsert_article("31", "https://example.org/a", "news", "2026-12-04", "31", source="watch")
    assert watch()["has_unseen"] is True
    seen_at = live.client.post("/watch/seen").json()["seen_at"]
    assert watch()["seen_at"] == seen_at and watch()["has_unseen"] is False
    # 본 뒤에 새 기사가 발견되면 다시 있음
    live.store.set_state("watch_seen_at", "2000-01-01T00:00:00+09:00")
    assert watch()["has_unseen"] is True


def test_live_glossary_endpoints(live):
    g = live.client.get("/glossary").json()
    assert g["entries"] == 257 and g["ambiguous"][0]["ko"] == "대학원"
    xlsx = (ROOT / "glossary" / "직제기구표_20261007.xlsx").read_bytes()
    p = live.client.post("/glossary/preview", files={"file": ("직제기구표.xlsx", xlsx)}).json()
    assert p["entries"] == 257 and p["added"] == [] and len(p["upload_id"]) == 32
    a = live.client.post("/glossary/apply", json={"upload_id": p["upload_id"], "filename": "직제기구표.xlsx"}).json()
    assert a["applied"] and live.client.get("/glossary/history").json()["history"][0]["history_id"] == a["history_id"]
    assert live.client.post("/glossary/rollback", json={"history_id": a["history_id"]}).json()["rolled_back"]
    bad = live.client.post("/glossary/preview", files={"file": ("x.xlsx", b"not excel")})
    assert bad.status_code == 422 and bad.json()["error"]["kind"] == "glossary"
    assert live.client.post("/glossary/apply", json={"upload_id": "zz"}).status_code == 422


# ═══ 여러 건 번역 (시작 시각·실패 기록) ═══════════════════════════
def _search(live, *ids):
    detail = live.svc.collector.client.get_detail  # 가짜 서버의 본문은 한 종류라 번호만 요청한 값으로 바꾼다
    live.svc.collector.client.get_detail = lambda article_id: {**detail(article_id), "pkId": int(article_id)}
    for i, article_id in enumerate(ids):
        live.site.add(article_id, f"202612011{i}0000", 143)
    return live.client.get("/articles", params={"from": "2026-12-01", "to": "2026-12-02"}).json()["articles"]


def _listed(live):
    r = live.client.get("/articles", params={"from": "2026-12-01", "to": "2026-12-02"}).json()
    return {a["article_id"]: a for a in r["articles"]}


def test_old_database_gets_translate_columns_and_keeps_rows(tmp_path):
    db = tmp_path / "old.db"
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE articles (article_id TEXT PRIMARY KEY, url TEXT NOT NULL, board TEXT NOT NULL, "
                  "published_date TEXT NOT NULL, title_ko TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'collected', "
                  "source TEXT NOT NULL DEFAULT 'search', first_seen_at TEXT NOT NULL, updated_at TEXT NOT NULL)")
        c.execute("INSERT INTO articles VALUES ('1','u','news','2026-12-01','옛 기사','published','watch','a','b')")
    c.close()
    row = Store(db).get_article("1")
    assert row["title_ko"] == "옛 기사" and row["status"] == "published"
    assert row["translate_started_at"] is None and row["translate_error"] is None
    assert Store(db).get_article("1")["title_ko"] == "옛 기사"  # 두 번 열어도 문제없음


def test_translate_requests_run_two_at_a_time_and_queued_ones_are_not_new(live, monkeypatch):
    ids = ["101", "102", "103"]
    _search(live, *ids)
    with live.store._conn() as c:
        c.execute("UPDATE articles SET source='watch'")
    assert live.client.get("/stats/today").json()["new_articles"] == 3
    assert all(a["translate_state"] is None for a in _listed(live).values())

    gate = threading.Event()
    fetch = live.svc.collector.fetch

    def slow_fetch(article_id, force=False):
        assert gate.wait(5)
        return fetch(article_id, force=force)

    monkeypatch.setattr(live.svc.collector, "fetch", slow_fetch)
    monkeypatch.setattr("common.store.now_kst", lambda: "2026-12-04T10:00:00+09:00")
    jobs = [live.client.post(f"/articles/{i}/translate").json() for i in ids]
    try:
        end = time.time() + 5
        while time.time() < end:
            states = sorted(a["translate_state"] for a in _listed(live).values())
            if states == ["queued", "running", "running"]:
                break
            time.sleep(0.02)
        assert states == ["queued", "running", "running"]
        # 대기 중인 기사도 '신규'에서 빠진다
        assert live.client.get("/stats/today").json()["new_articles"] == 0
        assert live.client.get("/watch/new").json()["count"] == 0

        monkeypatch.setattr("common.store.now_kst", lambda: "2026-12-04T11:00:00+09:00")
        again = live.client.post("/articles/103/translate").json()  # 중복 요청
        assert again["already_running"] and again["job_id"] == jobs[2]["job_id"]
        assert live.store.get_article("103")["translate_started_at"] == "2026-12-04T10:00:00+09:00"
    finally:
        gate.set()
    assert [wait_job(live.client, j["job_id"])["status"] for j in jobs] == ["succeeded"] * 3
    assert all(a["translate_state"] is None and a["status"] == "proofread" for a in _listed(live).values())


def test_failed_translation_is_remembered_and_cleared_on_retry(live, monkeypatch):
    _search(live, "201", "202")
    fetch = live.svc.collector.fetch

    def broken(article_id, force=False):
        if article_id == "201":
            raise ConfigError("필수 설정이 비어 있습니다.")
        return fetch(article_id, force=force)

    monkeypatch.setattr(live.svc.collector, "fetch", broken)
    bad = live.client.post("/articles/201/translate").json()["job_id"]
    good = live.client.post("/articles/202/translate").json()["job_id"]
    assert wait_job(live.client, bad)["status"] == "failed"
    assert wait_job(live.client, good)["status"] == "succeeded"  # 한 건의 실패는 다른 건에 영향 없음
    listed = _listed(live)
    assert listed["201"]["translate_state"] == "failed" and "필수 설정" in listed["201"]["translate_error"]
    assert listed["202"]["translate_state"] is None
    live.svc.jobs._jobs.clear()  # 서버를 다시 켠 상황
    assert _listed(live)["201"]["translate_state"] == "failed"

    monkeypatch.setattr(live.svc.collector, "fetch", fetch)
    retry = live.client.post("/articles/201/translate").json()["job_id"]
    assert wait_job(live.client, retry)["status"] == "succeeded"
    assert live.store.get_article("201")["translate_error"] is None
    assert _listed(live)["201"]["translate_state"] is None


def test_redo_proofread_keeps_first_start_time(live, monkeypatch):
    _search(live, "301")
    monkeypatch.setattr("common.store.now_kst", lambda: "2026-12-04T10:00:00+09:00")
    wait_job(live.client, live.client.post("/articles/301/translate").json()["job_id"])
    monkeypatch.setattr("common.store.now_kst", lambda: "2026-12-04T12:00:00+09:00")
    wait_job(live.client, live.client.post("/articles/301/translate?redo_proofread=true").json()["job_id"])
    assert live.store.get_article("301")["translate_started_at"] == "2026-12-04T10:00:00+09:00"


def test_sample_list_reports_translate_state(sample_client):
    params = {"from": "2026-12-01", "to": "2026-12-02"}
    articles = sample_client.get("/articles", params=params).json()["articles"]
    assert all(a["translate_state"] is None for a in articles)
    target = articles[0]["article_id"]
    job = sample_client.post(f"/articles/{target}/translate", headers={"X-Sample-Scenario": "fail"}).json()
    wait_job(sample_client, job["job_id"])
    failed = next(a for a in sample_client.get("/articles", params=params).json()["articles"]
                  if a["article_id"] == target)
    assert failed["translate_state"] == "failed" and "사용 한도" in failed["translate_error"]


# ═══ 현재 진행상황 ════════════════════════════════════════════════
def _progress(live):
    return {a["article_id"]: a for a in live.client.get("/progress").json()["articles"]}


def _publish(live, article_id, version=1):
    approved = make_article(live.tmp)
    approved.article_id, approved.version = article_id, version
    return live.client.post(f"/articles/{article_id}/publish", json=approved.model_dump(mode="json")).json()


def _translate(live, article_id):
    return wait_job(live.client, live.client.post(f"/articles/{article_id}/translate").json()["job_id"])


def test_progress_lists_only_started_articles_and_follows_the_stages(live):
    _search(live, "401", "402")
    assert _progress(live) == {}  # 검색만 한 기사는 없음
    _translate(live, "401")
    item = _progress(live)["401"]
    assert item["state"] == "review" and item["started_at"] and item["publish_id"] is None
    assert list(_progress(live)) == ["401"]

    live.wp.create_mode = "http500"
    assert _publish(live, "401")["status"] == "failed"
    item = _progress(live)["401"]
    assert item["state"] == "publish_failed" and item["message"]

    live.wp.create_mode = "ok"
    assert _publish(live, "401")["status"] == "success"
    item = _progress(live)["401"]
    assert item["state"] == "published" and item["post_url"] and item["publish_id"] and item["message"] is None


def test_progress_shows_unknown_publish_result(live):
    _search(live, "451")
    _translate(live, "451")
    live.store.log_publish("451", 1, "unknown", {"error": "응답 없음"})
    item = _progress(live)["451"]
    assert item["state"] == "publish_unknown" and item["message"] == "응답 없음"


def test_progress_shows_running_failed_and_interrupted(live, monkeypatch):
    _search(live, "501", "502")
    gate = threading.Event()

    def broken(article_id, force=False):
        assert gate.wait(5)
        raise ConfigError("필수 설정이 비어 있습니다.")

    monkeypatch.setattr(live.svc.collector, "fetch", broken)
    job = live.client.post("/articles/501/translate").json()["job_id"]
    try:
        assert _progress(live)["501"]["state"] in ("queued", "running")
    finally:
        gate.set()
    wait_job(live.client, job)
    item = _progress(live)["501"]
    assert item["state"] == "translate_failed" and "필수 설정" in item["message"]

    live.store.mark_translate_started("502")  # 번역 중에 서버가 꺼진 상황: 시작 기록만 남음
    live.svc.jobs._jobs.clear()
    assert _progress(live)["502"]["state"] == "interrupted"
    assert _progress(live)["501"]["state"] == "translate_failed"


def test_progress_includes_articles_translated_before_start_times_were_kept(live):
    _search(live, "601")
    _translate(live, "601")
    with live.store._conn() as c:
        c.execute("UPDATE articles SET translate_started_at=NULL")
    live.svc.jobs._jobs.clear()
    item = _progress(live)["601"]
    assert item["state"] == "review" and item["started_at"]


def test_acknowledge_hides_until_published_again(live):
    _search(live, "701")
    _translate(live, "701")
    _publish(live, "701")
    publish_id = _progress(live)["701"]["publish_id"]
    url = "/progress/701/acknowledge"
    assert live.client.post(url, json={"publish_id": publish_id}).status_code == 200
    assert live.client.post(url, json={"publish_id": publish_id}).status_code == 200  # 두 창에서 눌러도 오류 없음
    assert _progress(live) == {}
    live.svc.store = Store(live.store.db_path)  # 서버를 다시 켜도 숨긴 상태
    live.svc.jobs._jobs.clear()
    assert _progress(live) == {}
    assert live.client.get("/articles/701/draft").status_code == 200  # 초안·게시 이력은 남음
    assert live.client.get("/articles/701/publish-result").json()["status"] == "success"

    _publish(live, "701", version=2)
    item = _progress(live)["701"]
    assert item["state"] == "published" and item["publish_id"] != publish_id
    stale = live.client.post(url, json={"publish_id": publish_id})  # 옛 화면에서 누른 확인 완료
    assert stale.status_code == 422 and "새로고침" in stale.json()["error"]["message"]
    assert "701" in _progress(live)


def test_acknowledge_is_refused_before_publish_and_for_unknown_article(live):
    _search(live, "801")
    _translate(live, "801")
    r = live.client.post("/progress/801/acknowledge", json={"publish_id": 1})
    assert r.status_code == 422 and "게시가 완료된" in r.json()["error"]["message"]
    assert live.client.post("/progress/999999/acknowledge", json={"publish_id": 1}).status_code == 404
    assert live.client.post("/progress/801/acknowledge", json={}).status_code == 422


def test_sample_progress_and_acknowledge(sample_client):
    items = {a["article_id"]: a for a in sample_client.get("/progress").json()["articles"]}
    assert items["551959"]["state"] == "review" and items["551958"]["state"] == "published"
    assert "551975" not in items
    r = sample_client.post("/progress/551958/acknowledge", json={"publish_id": items["551958"]["publish_id"]})
    assert r.status_code == 200
    assert "551958" not in [a["article_id"] for a in sample_client.get("/progress").json()["articles"]]
    job = sample_client.post("/articles/551975/translate", headers={"X-Sample-Scenario": "fail"}).json()
    wait_job(sample_client, job["job_id"])
    failed = next(a for a in sample_client.get("/progress").json()["articles"] if a["article_id"] == "551975")
    assert failed["state"] == "translate_failed" and failed["started_at"]


def test_publishing_is_reported_until_the_request_finishes(live):
    _search(live, "901")
    _translate(live, "901")
    gate, entered = threading.Event(), threading.Event()
    real = live.svc.publisher_factory

    class Slow:
        def publish(self, approved):
            entered.set()
            assert gate.wait(5)
            return real().publish(approved)

    live.svc.publisher_factory = Slow
    assert _listed(live)["901"]["publishing"] is False and _listed(live)["901"]["publish"] is None
    results = []
    thread = threading.Thread(target=lambda: results.append(_publish(live, "901")))
    thread.start()
    try:
        assert entered.wait(5)
        assert _progress(live)["901"]["state"] == "publishing"
        assert _listed(live)["901"]["publishing"] is True
        assert live.client.get("/articles/901").json()["publishing"] is True
    finally:
        gate.set()
        thread.join(10)
    assert results[0]["status"] == "success"
    item = _progress(live)["901"]
    assert item["state"] == "published" and item["publish"] == {"version": 1, "status": "success"}
    assert live.client.get("/articles/901").json()["publishing"] is False


def test_publishing_flag_is_cleared_when_publish_raises(live):
    _search(live, "902")

    class Broken:
        def publish(self, approved):
            raise ConfigError("WordPress 설정이 없습니다.")

    live.svc.publisher_factory = Broken
    _publish(live, "902")
    assert live.client.get("/articles/902").json()["publishing"] is False


def test_review_pending_matches_the_progress_review_list(live):
    _search(live, "911", "912", "913")
    for article_id in ("911", "912", "913"):
        _translate(live, article_id)
    with live.store._conn() as c:  # 912는 교정에 실패해 1차 번역만 있는 초안, 911은 오래전에 번역한 초안
        c.execute("UPDATE articles SET status='translated' WHERE article_id='912'")
        c.execute("UPDATE articles SET translate_started_at='2026-01-01T00:00:00+09:00' WHERE article_id='911'")
    _publish(live, "913")
    review = sorted(a for a, item in _progress(live).items() if item["state"] == "review")
    assert review == ["911", "912"]
    assert live.client.get("/stats/today").json()["review_pending"] == len(review)


# ═══ 게시 상태 확인 · 다시 게시 ════════════════════════════════════
def test_post_status_and_republish_from_the_saved_approval(live):
    _search(live, "921", "922")
    _translate(live, "921")
    assert _publish(live, "921")["status"] == "success"

    def status():
        return live.client.get("/post-status", params={"article_id": ["921", "922"]}).json()["statuses"]

    assert status() == {"921": {"state": "published", "post_status": "publish", "version": 1, "republishable": True}}
    publish_id = _progress(live)["921"]["publish_id"]
    live.client.post("/progress/921/acknowledge", json={"publish_id": publish_id})
    translations = live.store.get_stage("921", "translate")

    live.wp.posts.clear()
    assert status()["921"]["state"] == "missing"
    again = live.client.post("/articles/921/republish").json()
    assert again["status"] == "success" and again["version"] == 1 and len(live.wp.posts) == 1
    assert status()["921"]["state"] == "published"
    assert _progress(live)["921"]["state"] == "published"          # 확인 완료했던 기사도 다시 보인다
    assert live.store.get_stage("921", "translate") == translations  # 다시 번역하지 않았다
    assert live.client.get("/articles/921").json()["republishable"] is True


def test_republish_needs_a_saved_approval(live):
    _search(live, "923")
    assert live.client.post("/articles/923/republish").status_code == 404
    live.store.log_publish("923", 1, "success", {"article_id": "923", "version": 1, "status": "success", "post_id": 7})
    assert live.client.get("/articles/923").json()["republishable"] is False   # 승인본을 저장하기 전에 게시한 기사
    assert live.client.post("/articles/923/republish").status_code == 404


def test_post_status_is_unknown_without_wordpress_settings(live):
    _search(live, "924")
    live.store.log_publish("924", 1, "success", {"article_id": "924", "version": 1, "status": "success", "post_id": 7})

    def unconfigured():
        raise ConfigError("WordPress 설정이 없습니다.")

    live.svc.publisher_factory = unconfigured
    found = live.client.get("/post-status", params={"article_id": "924"}).json()["statuses"]
    assert found["924"]["state"] == "unknown"


def test_progress_checks_wordpress_and_reuses_the_result(live, monkeypatch):
    """진행상황이 홈페이지에서 사라진 글을 직접 판단한다 (웹앱·플로팅 창이 같은 결과를 쓴다)."""
    _search(live, "925")
    _translate(live, "925")
    assert _publish(live, "925")["status"] == "success"
    item = _progress(live)["925"]
    assert item["state"] == "published" and item["post"]["state"] == "published"

    live.wp.posts.clear()
    assert _progress(live)["925"]["state"] == "published"   # 1분 안에는 확인 결과를 다시 쓴다
    monkeypatch.setattr("api.backend.LiveBackend.POST_CHECK_SEC", 0)
    item = _progress(live)["925"]
    assert item["state"] == "missing" and item["post"] == {
        "state": "missing", "post_status": None, "version": 1, "republishable": True}
    assert live.client.get("/stats/today").json()["review_pending"] == 0


def test_progress_survives_a_wordpress_error(live):
    _search(live, "926")
    live.store.log_publish("926", 1, "success", {"article_id": "926", "version": 1, "status": "success", "post_id": 7})

    def broken():
        raise RuntimeError("WordPress 응답 없음")

    live.svc.publisher_factory = broken
    item = _progress(live)["926"]
    assert item["state"] == "published" and item["post"] is None


# ═══ 작업 관리 ════════════════════════════════════════════════════
def test_job_manager_does_not_start_duplicate_running_job():
    jm = JobManager()
    gate, started = threading.Event(), []

    def slow(progress):
        started.append(1)
        progress("translate", "번역 중")
        gate.wait(2)
        return {"ok": True}

    j1, new1 = jm.submit("translate", "1", slow)
    j2, new2 = jm.submit("translate", "1", slow)
    assert j1 is j2 and new1 and not new2
    j3, new3 = jm.submit("translate", "2", slow)  # 다른 기사는 따로
    assert new3 and j3 is not j1
    gate.set()
    for _ in range(100):
        if j1.status == "succeeded" and j3.status == "succeeded":
            break
        time.sleep(0.02)
    assert j1.status == "succeeded" and j1.result == {"ok": True} and len(started) == 2
    j4, new4 = jm.submit("translate", "1", lambda p: {})  # 끝난 뒤에는 다시 시작할 수 있다
    assert new4 and j4 is not j1
    jm.shutdown()


def test_job_manager_records_unexpected_errors_without_leaking_details():
    jm = JobManager()
    j, _ = jm.submit("translate", "1", lambda p: 1 / 0)
    for _ in range(100):
        if j.status == "failed":
            break
        time.sleep(0.02)
    assert j.error["kind"] == "internal" and "logs/app.log" in j.error["message"] and "division" not in j.error["message"]
    jm.shutdown()


# ═══ 기사 단위 '확인 필요' 표시: 목록에는 기사 수, 기사에 들어가면 항목 수 ═══════════════
def test_live_confirm_counts_per_article_and_in_totals(live):
    from translation.base import Flag

    live.site.add(551959, "20261201111619", 143, "뉴스 기사")
    live.site.add(551958, "20261201103009", 143, "다른 기사")
    live.translator.flags = [Flag("K-MOOC", "K-MOOC")]  # 551959 본문에 있는 용어 → 확인 항목 1건
    live.client.get("/articles", params={"from": "2026-12-01", "to": "2026-12-02"})
    before = live.client.get("/articles", params={"from": "2026-12-01", "to": "2026-12-02"}).json()["articles"]
    assert {a["article_id"]: a["confirm_count"] for a in before} == {"551959": None, "551958": None}  # 초안이 아직 없다

    wait_job(live.client, live.client.post("/articles/551959/translate").json()["job_id"])
    items = live.client.get("/articles", params={"from": "2026-12-01", "to": "2026-12-02"}).json()["articles"]
    assert {a["article_id"]: a["confirm_count"] for a in items} == {"551959": 1, "551958": None}
    assert live.client.get("/articles/551959").json()["confirm_count"] == 1
    draft = live.client.get("/articles/551959/draft").json()
    assert len(draft["confirm_items"]) == 1
    assert draft["confirm_items"][0]["label"] == "공식 영문명이 확실하지 않음 — 확인 필요"  # 코드가 아닌 담당자용 문장

    s = live.client.get("/stats/today").json()
    assert s["needs_confirmation"] == 1 and s["confirm_items_total"] == 1 and s["review_pending"] == 1


def test_articles_without_confirm_items_are_not_counted_as_needing_confirmation(live):
    live.site.add(551959, "20261201111619", 143, "뉴스 기사")
    live.client.get("/articles", params={"from": "2026-12-01", "to": "2026-12-02"})
    wait_job(live.client, live.client.post("/articles/551959/translate").json()["job_id"])
    s = live.client.get("/stats/today").json()
    assert s["review_pending"] == 1 and s["needs_confirmation"] == 0 and s["confirm_items_total"] == 0
    assert live.client.get("/articles/551959").json()["confirm_count"] == 0


def test_sample_mode_list_and_detail_agree_on_confirm_counts(sample_client):
    def listed(i):
        r = sample_client.get("/articles", params={"from": "2026-12-01", "to": "2026-12-02"}).json()["articles"]
        return next(a["confirm_count"] for a in r if a["article_id"] == i)

    assert (listed("551959"), listed("551975"), listed("551958")) == (2, None, 0)
    assert sample_client.get("/articles/551959").json()["confirm_count"] == 2
    wait_job(sample_client, sample_client.post("/articles/551975/translate").json()["job_id"])
    assert listed("551975") == 2 and sample_client.get("/articles/551975").json()["confirm_count"] == 2
