import json
from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from collector.client import CollectError, SogangClient
from collector.images import resolve_local
from collector.service import CollectorService
from collector.watcher import Watcher
from common.config import get_settings
from common.models import Board
from common.store import Store

FIX = Path(__file__).parent / "fixtures"
KST = timezone(timedelta(hours=9))
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 20


class FakeSite:
    """가짜 서강대 서버. 게시물 목록을 갖고 목록·상세·사진 요청에 답한다."""

    def __init__(self):
        self.posts = []  # dict(pkId, regDate, configId, title) 최신순
        self.requests = []
        self.fail_boards = set()

    def add(self, pk, reg, config=143, title=None):
        self.posts.append({"pkId": pk, "regDate": reg, "configId": config, "title": title or f"기사 {pk}"})
        self.posts.sort(key=lambda p: p["regDate"], reverse=True)

    def __call__(self, req: httpx.Request) -> httpx.Response:
        self.requests.append(req.url.path)
        path = req.url.path
        if path.endswith("/BbsData/boardList"):
            # 실서버처럼 bbsConfigFk가 여러 개여도 첫 번째 게시판만 돌려준다
            ids = {int(req.url.params.get_list("bbsConfigFk")[0])}
            if ids & self.fail_boards:
                return httpx.Response(500)
            rows = [p for p in self.posts if p["configId"] in ids]
            n, size = int(req.url.params["pageNum"]), int(req.url.params["pageSize"])
            page = rows[(n - 1) * size: n * size]
            return httpx.Response(200, json={"statusCode": 200, "data": {
                "list": page, "hasNextPage": n * size < len(rows)}})
        if path.endswith("/BbsData"):
            data = json.loads((FIX / "detail_551959_trimmed.json").read_text(encoding="utf-8"))["data"]
            return httpx.Response(200, json={"statusCode": 200, "data": data})
        if path.startswith("/dataview/"):
            return httpx.Response(200, content=PNG, headers={"content-type": "image/png"})
        return httpx.Response(404)


@pytest.fixture
def env(tmp_path):
    settings = replace(get_settings(), data_dir=tmp_path, request_interval=0)
    site = FakeSite()
    client = SogangClient(settings, transport=httpx.MockTransport(site), sleep=lambda s: None)
    store = Store(tmp_path / "t.db")
    return settings, site, client, store


# --- 기간 검색 --------------------------------------------------
def test_search_returns_only_range_newest_first_and_stops_early(env):
    settings, site, client, store = env
    for i in range(40):  # 하루에 1건씩 40일치: pk 1000+i, 11월 1일부터
        d = date(2026, 11, 1) + timedelta(days=i)
        site.add(1000 + i, d.strftime("%Y%m%d") + "100000")
    svc = CollectorService(client, store, settings, page_size=5)
    result = svc.search(date(2026, 11, 20), date(2026, 11, 25))
    assert [a.published_date.day for a in result] == [25, 24, 23, 22, 21, 20]
    # 뉴스 게시판은 11/20 이전 글만 있는 6번째 페이지에서 멈춘다(전체 8페이지를 다 보지 않는다).
    # 나머지 두 게시판은 글이 없어 각 1번. 멈추지 않았다면 8+1+1=10번.
    list_calls = [p for p in site.requests if p.endswith("boardList")]
    assert len(list_calls) == 8


def test_search_dedupes_in_store_and_is_repeatable(env):
    settings, site, client, store = env
    site.add(1, "20261105100000")
    site.add(2, "20261106100000", config=610)
    svc = CollectorService(client, store, settings)
    first = svc.search(date(2026, 11, 1), date(2026, 11, 30))
    second = svc.search(date(2026, 11, 1), date(2026, 11, 30))
    assert [a.article_id for a in first] == [a.article_id for a in second] == ["2", "1"]
    assert first[0].board is Board.PEOPLE
    assert len(store.list_articles()) == 2


def test_search_covers_every_board_even_though_server_returns_one_board_per_call(env):
    settings, site, client, store = env
    site.add(1, "20261201100000", 143)
    site.add(2, "20261201110000", 610)
    site.add(3, "20261201120000", 58)
    result = CollectorService(client, store, settings).search(date(2026, 12, 1), date(2026, 12, 1))
    assert [a.board for a in result] == [Board.RESEARCH, Board.PEOPLE, Board.NEWS]


def test_search_board_filter(env):
    settings, site, client, store = env
    site.add(1, "20261105100000", 143)
    site.add(2, "20261105110000", 610)
    svc = CollectorService(client, store, settings)
    result = svc.search(date(2026, 11, 5), date(2026, 11, 5), [Board.RESEARCH])
    assert result == []


def test_search_range_boundaries_are_inclusive_in_kst(env):
    settings, site, client, store = env
    site.add(1, "20261130235959")
    site.add(2, "20261201000000")
    site.add(3, "20261031235959")
    result = CollectorService(client, store, settings).search(date(2026, 11, 1), date(2026, 11, 30))
    assert [a.article_id for a in result] == ["1"]


@pytest.mark.parametrize("a,b", [(date(2026, 12, 2), date(2026, 12, 1)), (date(2026, 11, 1), date(2026, 12, 2))])
def test_search_validates_range(env, a, b):
    settings, site, client, store = env
    with pytest.raises(ValueError):
        CollectorService(client, store, settings).search(a, b)


def test_search_31_days_is_allowed(env):
    settings, site, client, store = env
    CollectorService(client, store, settings).search(date(2026, 11, 1), date(2026, 12, 1))


# --- 기사 가져오기 ----------------------------------------------
def test_fetch_downloads_photos_and_caches(env):
    settings, site, client, store = env
    svc = CollectorService(client, store, settings)
    a = svc.fetch("551959")
    assert len(a.photos) == 2
    for p in a.photos:
        assert resolve_local(p.local_path).read_bytes() == PNG
    assert store.get_article("551959")["status"] == "detail_fetched"
    n = len(site.requests)
    again = svc.fetch("551959")
    assert again.photos[0].local_path == a.photos[0].local_path
    assert len(site.requests) == n  # 저장된 결과를 써서 서버를 다시 부르지 않는다


def test_fetch_resumes_after_photo_failure(env):
    settings, site, client, store = env
    svc = CollectorService(client, store, settings)
    real = site.__call__
    state = {"images": 0}

    def flaky(req):
        if req.url.path.startswith("/dataview/"):
            state["images"] += 1
            if state["images"] == 2:
                return httpx.Response(200, content=b"<html>", headers={"content-type": "text/html"})
        return real(req)

    svc.client = SogangClient(settings, transport=httpx.MockTransport(flaky), sleep=lambda s: None)
    with pytest.raises(CollectError):
        svc.fetch("551959")
    assert store.get_stage("551959", "detail") is None  # 실패는 성공 결과로 남지 않는다
    # 다시 실행하면 이미 받은 첫 사진은 건너뛰고 나머지만 받는다
    a = svc.fetch("551959")
    assert state["images"] == 3
    assert all(p.local_path for p in a.photos)


def test_fetch_rejects_mismatched_article(env):
    settings, site, client, store = env
    with pytest.raises(CollectError):
        CollectorService(client, store, settings).fetch("999999")  # 서버가 551959를 돌려줌


# --- 정기 감시 --------------------------------------------------
def make_watcher(env, now):
    settings, site, client, store = env
    holder = {"now": now}
    w = Watcher(client, store, settings, clock=lambda: holder["now"], page_size=5)
    return w, holder


def test_watcher_counts_only_articles_after_baseline_and_dedupes(env):
    settings, site, client, store = env
    site.add(1, "20261201100000")  # 최초 실행(12/2 12:00) 전에 게시 → 신규 아님
    w, clock = make_watcher(env, datetime(2026, 12, 2, 12, 0, tzinfo=KST))
    assert all(r.new == [] for r in w.run_once().values())

    site.add(3, "20261202170000", 610)
    clock["now"] = datetime(2026, 12, 2, 17, 10, tzinfo=KST)
    res = w.run_once()
    assert [a.article_id for a in res[Board.PEOPLE].new] == ["3"]
    assert res[Board.NEWS].new == []

    clock["now"] = datetime(2026, 12, 2, 17, 20, tzinfo=KST)
    assert all(r.new == [] for r in w.run_once().values())  # 같은 글을 다시 신규로 세지 않는다


def test_watcher_first_run_counts_post_after_baseline_as_new(env):
    settings, site, client, store = env
    site.add(1, "20261201100000")
    site.add(2, "20261202160000")
    w, clock = make_watcher(env, datetime(2026, 12, 2, 12, 0, tzinfo=KST))
    res = w.run_once()
    assert [a.article_id for a in res[Board.NEWS].new] == ["2"]  # 12:00 이후(16:00)에 게시된 글만
    assert res[Board.NEWS].new[0].first_seen_at is not None
    assert store.get_watch("news")["last_article_id"] == "2"


def test_watcher_ignores_articles_already_found_by_search(env):
    settings, site, client, store = env
    site.add(2, "20261202160000")
    CollectorService(client, store, settings).search(date(2026, 12, 2), date(2026, 12, 2))
    w, _ = make_watcher(env, datetime(2026, 12, 2, 12, 0, tzinfo=KST))
    assert w.run_once()[Board.NEWS].new == []  # 이미 저장된 기사는 신규로 중복 집계하지 않는다
    assert len(store.list_articles()) == 1


def test_watcher_isolates_board_failure(env):
    settings, site, client, store = env
    site.add(1, "20261202160000", 143)
    site.add(2, "20261202160100", 610)
    site.fail_boards = {143}
    w, _ = make_watcher(env, datetime(2026, 12, 2, 12, 0, tzinfo=KST))
    res = w.run_once()
    assert res[Board.NEWS].error and "http" in res[Board.NEWS].error
    assert [a.article_id for a in res[Board.PEOPLE].new] == ["2"]  # 다른 게시판은 계속 처리
    assert store.get_watch("news")["last_success_at"] is None  # 실패한 게시판은 성공 시각을 갱신하지 않음
    assert store.get_watch("people")["last_success_at"]

    site.fail_boards = set()  # 복구되면 놓친 구간부터 다시 본다
    res = w.run_once()
    assert [a.article_id for a in res[Board.NEWS].new] == ["1"]


def test_watcher_catches_up_after_long_pause(env):
    settings, site, client, store = env
    w, clock = make_watcher(env, datetime(2026, 12, 1, 9, 0, tzinfo=KST))
    w.run_once()
    for i in range(12):  # 멈춰 있는 동안 12건이 올라옴 (page_size 5 → 3페이지)
        site.add(100 + i, f"20261201{10 + i:02d}0000")
    clock["now"] = datetime(2026, 12, 3, 9, 0, tzinfo=KST)
    assert len(w.run_once()[Board.NEWS].new) == 12


def test_fetch_force_reparses_the_body_but_reuses_downloaded_photos(env):
    settings, site, client, store = env
    svc = CollectorService(client, store, settings)
    svc.fetch("551959")
    detail_calls = lambda: sum(1 for p in site.requests if p.endswith("/BbsData"))
    images = lambda: sum(1 for p in site.requests if p.startswith("/dataview/"))
    d0, i0 = detail_calls(), images()
    svc.fetch("551959")                      # 저장된 결과를 그대로 쓴다
    assert (detail_calls(), images()) == (d0, i0)
    svc.fetch("551959", force=True)          # 본문은 다시 받아 정제하지만 이미 받은 사진은 재사용한다
    assert detail_calls() == d0 + 1 and images() == i0
