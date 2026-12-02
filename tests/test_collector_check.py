from dataclasses import replace
from datetime import date

import httpx

from collector.check import format_report, run_checks
from collector.client import SogangClient
from common.config import get_settings
from tests.test_collector_service import FakeSite


def make(site):
    s = replace(get_settings(), request_interval=0)
    return SogangClient(s, transport=httpx.MockTransport(site), sleep=lambda x: None), s


def fill(site):
    # 세 게시판에 날짜가 하루씩 다른 글을 여러 페이지 분량으로 채운다
    pk = 1000
    for cfg in (143, 610, 58):
        for i in range(40):
            d = date(2026, 12, 2).toordinal() - i
            day = date.fromordinal(d)
            site.add(pk, day.strftime("%Y%m%d") + "100000", cfg, f"기사 {pk}")
            pk += 1


def test_check_passes_against_a_well_behaved_site():
    site = FakeSite()
    fill(site)
    client, s = make(site)
    checks = run_checks(client, s, today=date(2026, 12, 2))
    names = {c.name: c for c in checks}
    assert not [c for c in checks if c.status == "fail"], format_report(checks)
    assert names["31일 기간 검색"].status == "ok" and "{'news': 31" in names["31일 기간 검색"].detail
    assert names["날짜 경계"].status == "ok" and names["사진 내려받기"].status == "ok"
    assert all(names[f"기사 상세 [{b}]"].status == "ok" for b in ("서강 뉴스", "서강 피플", "연구 성과"))
    report = format_report(checks)
    assert "요약: 통과" in report and "✔" in report


def test_check_notices_a_pinned_post_that_breaks_the_order():
    site = FakeSite()
    fill(site)
    # 오래된 날짜의 글이 맨 앞(고정글)에 나오는 상황: 목록 순서를 조작한다
    orig = site.__call__

    def pinned_first(req):
        resp = orig(req)
        if req.url.path.endswith("/boardList") and req.url.params.get("bbsConfigFk") == "143" and req.url.params["pageNum"] == "1":
            import json
            body = json.loads(resp.content)
            body["data"]["list"].insert(0, {**body["data"]["list"][-1], "pkId": 999, "regDate": "20200101100000"})
            return httpx.Response(200, json=body)
        return resp

    client, s = make(site)
    client._http = httpx.Client(base_url=client._http.base_url, transport=httpx.MockTransport(pinned_first),
                                headers=client._http.headers)
    checks = run_checks(client, s, today=date(2026, 12, 2))
    order = next(c for c in checks if c.name.startswith("페이지 이동"))
    assert order.status == "warn" and "고정글" in order.detail


def test_check_reports_connection_failure_without_crashing():
    site = FakeSite()
    site.fail_boards = {143, 610, 58}
    client, s = make(site)
    checks = run_checks(client, s, today=date(2026, 12, 2))
    assert checks and all(c.status == "fail" for c in checks)  # 연결이 안 되면 첫 점검에서 멈추고 실패로 보고
    assert "http" in checks[0].detail
