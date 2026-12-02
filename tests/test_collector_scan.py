from dataclasses import replace
from datetime import date

import httpx

from collector.client import SogangClient
from collector.scan import features, format_report, pick_candidates, scan
from collector.parser import parse_detail
from common.config import get_settings
from tests.test_collector_service import FakeSite
from tests.test_collector_parser import clean


def test_features_describe_the_article_type():
    from common.models import CollectedArticle
    body, ctx = clean('<p>글</p><table><tr><td>가</td></tr></table><iframe src="https://www.youtube.com/embed/x"></iframe>'
                      '<p><a href="https://give.sogang.ac.kr/"><img src="/b.png"></a></p><p><img src="/c.jpg"></p>')
    a = CollectedArticle(article_id="1", url="u", board="news", title_ko="t", published_at="2026-12-01T10:00:00+09:00",
                         body_html=body, photos=ctx.photos, warnings=ctx.warnings)
    f = features(a)
    assert (f["tables"], f["embeds"], f["photos"], f["captions"], f["linked_photos"]) == (1, 1, 2, 0, 1)


def test_scan_reports_every_article_and_suggests_unusual_types():
    site = FakeSite()
    for i in range(5):
        site.add(1000 + i, f"2026120{i + 1}100000", 143, f"기사 {i}")
    s = replace(get_settings(), request_interval=0)
    client = SogangClient(s, transport=httpx.MockTransport(site), sleep=lambda x: None)
    rows = scan(client, s, date(2026, 12, 1), date(2026, 12, 5), out=lambda x: None)
    assert len(rows) == 5 and not any(r.error for r in rows)
    text = format_report(rows)
    assert "기사 5건 확인" in text and "본문" in text and "번역을 시험해 볼 만한 기사" in text
    assert "python -m translation run" in text


def test_pick_candidates_groups_by_type():
    from collector.scan import Row
    rows = [Row("1", "news", "2026-12-01", "표", 100, 1, 1, 1, 0, 0), Row("2", "people", "2026-12-01", "영상", 100, 0, 0, 0, 1, 0),
            Row("3", "news", "2026-12-01", "사진 많음", 100, 7, 3, 0, 0, 0), Row("4", "news", "2026-12-01", "실패", 0, 0, 0, 0, 0, 0, error="x")]
    names = [n for n, _ in pick_candidates(rows)]
    assert names[:4] == ["표가 있는 기사", "영상·임베드가 있는 기사", "사진이 6장 이상인 기사", "캡션이 없는 사진이 있는 기사"]
    assert "수집에 실패한 기사" in names
