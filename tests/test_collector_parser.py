import json
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from collector.client import CollectError
from collector.parser import _Ctx, clean_body, parse_detail, parse_list_item
from common.models import Board

FIX = Path(__file__).parent / "fixtures"
KST = timezone(timedelta(hours=9))


def load(name):
    return json.loads((FIX / name).read_text(encoding="utf-8"))["data"]


# --- 목록 -------------------------------------------------------
def test_parse_list_item():
    item = load("boardlist_all_page1_3items.json")["list"][0]
    a = parse_list_item(item)
    assert a.article_id == "551975"
    assert a.board is Board.NEWS
    assert a.published_date == date(2026, 12, 2)
    assert a.published_at == datetime(2026, 12, 2, 16, 10, 41, tzinfo=KST)
    assert a.url == "https://www.sogang.ac.kr/ko/detail/551975"
    assert a.title_ko.startswith("성래은 영원무역그룹")


@pytest.mark.parametrize("patch", [{"regDate": "2026-12-02"}, {"configId": 999}, {"pkId": None}])
def test_parse_list_item_rejects_bad_data(patch):
    item = {**load("boardlist_all_page1_3items.json")["list"][0], **patch}
    with pytest.raises(CollectError) as e:
        parse_list_item(item)
    assert e.value.kind == "bad_response"


# --- 상세: 세 게시판 샘플 ----------------------------------------
def test_news_detail():
    a = parse_detail(load("detail_551959_trimmed.json"))
    assert a.article_id == "551959" and a.board is Board.NEWS
    assert a.published_at == datetime(2026, 12, 1, 11, 16, 19, tzinfo=KST)
    assert [p.photo_id for p in a.photos] == ["p1", "p2"]
    assert a.photos[0].source_url == \
        "https://www.sogang.ac.kr/dataview/board/143/c3218605-731c-4f1f-98f3-348f4f43cdce.jpg"
    assert a.photos[0].caption_ko == "제7회 서강 K-MOOC 페스티벌"  # ▲ 기호는 뗀다
    assert a.photos[1].caption_ko.startswith("첫째 날 강연을 맡은 신효정 교수")
    b = a.body_html
    assert "style=" not in b and "&nbsp;" not in b and "<span" not in b
    # 제목 문단과 ※ 안내 문단은 그대로 둔다 (합의사항 2-12)
    assert b.startswith("<p><strong>교수학습센터, ‘제7회 서강 K-MOOC 페스티벌’ 개최</strong></p>")
    assert "※ 서강대학교 교수학습센터 02-3274-4900," in b
    assert '<a href="mailto:sgmooc@sogang.ac.kr">sgmooc@sogang.ac.kr</a>' in b
    assert '<figure data-photo-id="p1"><img src="https://www.sogang.ac.kr/dataview/' in b
    assert "<figcaption>제7회 서강 K-MOOC 페스티벌</figcaption>" in b
    assert "▲" not in b
    assert a.thumbnail_url.endswith("551959_1.jpg?sg=썸네일.jpg")


def test_people_detail_keeps_two_line_title_and_png():
    a = parse_detail(load("detail_551968_people_trimmed.json"))
    assert a.board is Board.PEOPLE
    assert a.title_ko == "한국법학교수회 제18대 회장 선출"
    # 본문 첫 두 문단(두 줄짜리 제목)은 title 필드와 달라도 그대로 유지
    assert a.body_html.startswith(
        "<p><strong>법학전문대학원 임지봉 교수,</strong></p><p><strong>한국법학교수회 제18대 회장 선출</strong></p>")
    assert a.photos[1].source_url.endswith(".png")
    assert a.photos[1].caption_ko == "한국법학교수회 회장 당선 기념사진"


def test_research_detail_joins_multiline_caption_and_keeps_link_paragraph():
    a = parse_detail(load("detail_551876_research_trimmed.json"))
    assert a.board is Board.RESEARCH
    assert a.photos[0].caption_ko == "(좌측부터) 화공생명공학과 류재건 교수, 권진용 석박통합과정"
    # <br>로 나뉜 캡션은 한 문장으로
    assert a.photos[1].caption_ko == ("기능성 프라이머 도입을 통한 고성능 실리콘 전극 구현 메커니즘(왼쪽)과 "
                                      "실리콘 고함량 전극의 수명 특성(오른쪽)")
    # ▶ 문단은 캡션이 아니라 일반 문단
    assert ('<p><strong>▶관련 링크:</strong> <a href="https://advanced.onlinelibrary.wiley.com/doi/'
            '10.1002/adma.75684?af=R">https://advanced.onlinelibrary.wiley.com/doi/10.1002/adma.75684?af=R</a></p>'
            ) in a.body_html
    assert "▶관련 링크" not in (a.photos[1].caption_ko or "")


def test_empty_content_is_a_failure():
    data = {**load("detail_551959_trimmed.json"), "content": "<p>&nbsp;</p>"}
    with pytest.raises(CollectError):
        parse_detail(data)


# --- 본문 정제: 예외 요소 ----------------------------------------
def clean(html):
    ctx = _Ctx()
    return clean_body(html, ctx), ctx


def test_image_without_caption_has_no_figcaption():
    out, ctx = clean('<p><img src="/dataview/a.jpg"></p><p>다음 문단</p>')
    assert out == ('<figure data-photo-id="p1"><img src="https://www.sogang.ac.kr/dataview/a.jpg"></figure>'
                   '<p>다음 문단</p>')
    assert ctx.photos[0].caption_ko is None


def test_caption_found_across_blank_paragraph():
    out, ctx = clean('<p><img src="/a.jpg"></p><p>&nbsp;</p><p><strong>▲ 설명</strong></p>')
    assert ctx.photos[0].caption_ko == "설명"
    assert "<figcaption>설명</figcaption>" in out


def test_plain_paragraph_starting_with_triangle_after_text_is_not_stolen():
    out, ctx = clean("<p>본문</p><p>▲ 사진이 없는 문단</p>")
    assert ctx.photos == []
    assert "▲ 사진이 없는 문단" in out


def test_table_is_kept():
    out, ctx = clean('<table><tbody><tr><th>구분</th><th colspan="2">내용</th></tr>'
                     '<tr><td>가</td><td>나</td><td>다</td></tr></tbody></table>')
    assert out == ('<table><tr><th>구분</th><th colspan="2">내용</th></tr>'
                   '<tr><td>가</td><td>나</td><td>다</td></tr></table>')
    assert any("표" in w for w in ctx.warnings)


def test_youtube_iframe_kept_and_other_embeds_become_links():
    out, ctx = clean('<p><iframe src="https://www.youtube.com/embed/abc"></iframe></p>'
                     '<iframe src="https://evil.example.com/x"></iframe>'
                     '<video><source src="/dataview/v.mp4"></video>')
    assert '<iframe src="https://www.youtube.com/embed/abc" allowfullscreen></iframe>' in out
    assert '<a href="https://evil.example.com/x">https://evil.example.com/x</a>' in out
    assert '<a href="https://www.sogang.ac.kr/dataview/v.mp4">' in out
    assert "<iframe src=\"https://evil" not in out
    assert len(ctx.warnings) == 2


def test_script_removed_javascript_link_unwrapped_text_kept():
    out, ctx = clean('<script>alert(1)</script><p>글 <a href="javascript:x()">링크</a></p>')
    assert "script" not in out and "javascript" not in out
    assert out == "<p>글 링크</p>"


def test_lists_and_headings_kept():
    out, _ = clean("<h3>소제목</h3><ul><li>하나</li><li><strong>둘</strong></li></ul>")
    assert out == "<h3>소제목</h3><ul><li>하나</li><li><strong>둘</strong></li></ul>"


def test_text_is_escaped():
    out, _ = clean("<p>A &lt; B &amp; C</p>")
    assert out == "<p>A &lt; B &amp; C</p>"


# --- 실제 기사(551889)에서 찾은 구조: 캡션이 사진과 같은 문단, 링크로 감싼 사진 ---------------------
@pytest.mark.parametrize("html", [
    '<p><img src="/a.jpg"><br><strong>▲ 설명 하나</strong></p>',       # 사진 뒤에 캡션
    '<p><strong>▲ 설명 하나</strong><br><img src="/a.jpg"></p>',       # 사진 앞에 캡션
    '<p style="text-align:center"><img src="/a.jpg"><br/><span><strong>▲ 설명 하나</strong></span></p>',
])
def test_caption_in_the_same_paragraph_as_the_photo_is_attached(html):
    out, ctx = clean(html)
    assert ctx.photos[0].caption_ko == "설명 하나"
    assert out == ('<figure data-photo-id="p1"><img src="https://www.sogang.ac.kr/a.jpg">'
                   '<figcaption>설명 하나</figcaption></figure>')
    assert ctx.warnings == []  # '글과 사진이 섞여 있어' 경고가 더 이상 나오지 않는다


def test_photo_wrapped_in_a_link_keeps_the_link_and_leaves_no_empty_paragraph():
    out, ctx = clean('<p>끝 문단</p><p><a href="https://give.sogang.ac.kr/"><img src="/b.png"></a></p>')
    assert out == ('<p>끝 문단</p><figure data-photo-id="p1" data-link="https://give.sogang.ac.kr/">'
                   '<img src="https://www.sogang.ac.kr/b.png"></figure>')
    assert ctx.photos[0].link == "https://give.sogang.ac.kr/"
    out, _ = clean('<p><a href="javascript:x()"><img src="/b.png"></a></p>')  # 위험한 링크는 버린다
    assert "data-link" not in out


def test_a_caption_inside_the_photo_paragraph_does_not_steal_the_next_paragraph():
    out, ctx = clean('<p><img src="/a.jpg"><br><strong>▲ 첫째</strong></p><p>▲ 다음 사진 설명</p><p><img src="/b.jpg"></p>')
    assert ctx.photos[0].caption_ko == "첫째" and ctx.photos[1].caption_ko is None
    assert "<p>▲ 다음 사진 설명</p>" in out


def test_article_551889_like_structure():
    body = ('<p><strong>제목</strong></p><p><img src="/a.jpg"><br><strong>▲ 반갑게 인사하는 동문들</strong></p>'
            '<p>본문 문단입니다.</p><p><img src="/b.jpg"></p><p><strong>▲ 축사를 전하는 회장</strong></p>'
            '<p><strong>▲ 성과를 발표하는 부총장</strong><br><img src="/c.jpg"></p>'
            '<p><a href="https://give.sogang.ac.kr/"><img src="/banner.jpg"></a></p>')
    out, ctx = clean(body)
    assert [p.caption_ko for p in ctx.photos] == ["반갑게 인사하는 동문들", "축사를 전하는 회장", "성과를 발표하는 부총장", None]
    assert ctx.photos[3].link == "https://give.sogang.ac.kr/"
    assert "▲" not in out and "<p></p>" not in out and "<a></a>" not in out and 'href="https://give.sogang.ac.kr/"></a>' not in out
    assert ctx.warnings == []
