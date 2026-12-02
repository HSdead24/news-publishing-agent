import json
import os

import pytest

from glossary.matcher import Glossary, hint_lines, missing_official_names, unique_terms


@pytest.fixture(scope="module")
def g():
    return Glossary()  # 실제 glossary/glossary.json


def terms(g, text):
    return [(m.ko, m.en) for m in g.find(text)]


def test_finds_term_with_particle(g):
    assert terms(g, "발전홍보팀은 오늘 행사를 열었다") == [("발전홍보팀", "Office of Public Affairs")]
    assert terms(g, "본교 발전홍보팀에서 발표") == [("발전홍보팀", "Office of Public Affairs")]


def test_longest_term_wins_over_contained_term(g):
    assert terms(g, "인문대학행정팀과 협의") == \
        [("인문대학행정팀", "College of Humanities Administration Office")]
    # 같은 글자가 들어 있어도 긴 이름만 남는다
    assert [m.ko for m in g.find("인문대학행정팀")] == ["인문대학행정팀"]


def test_does_not_match_inside_longer_words(g):
    assert g.find("서울대학교 총장") and [m.ko for m in g.find("서울대학교 총장")] == ["총장"]  # '대학' 아님
    assert g.find("대학원생들이 참여") == []
    assert g.find("한양대학교 이태경 교수") == []


def test_law_school_and_ambiguous_graduate_school(g):
    ms = g.find("법학전문대학원 임지봉 교수가 대학원 과정을 소개했다")
    assert [m.ko for m in ms] == ["법학전문대학원", "대학원"]
    assert ms[0].en == "Law School" and not ms[0].ambiguous
    assert ms[1].ambiguous and ms[1].alternatives == ["Graduate School"]


def test_head_suffix_jang_allowed(g):
    assert [m.ko for m in g.find("발전홍보팀장이 말했다")] == ["발전홍보팀"]


def test_matches_have_positions_and_do_not_overlap(g):
    text = "인문대학과 사회과학대학, 발전홍보팀"
    ms = g.find(text)
    for m in ms:
        assert text[m.start:m.end] == m.ko
    assert all(a.end <= b.start for a, b in zip(ms, ms[1:]))
    assert [m.ko for m in ms] == ["인문대학", "사회과학대학", "발전홍보팀"]


def test_preceded_by_word_char_is_rejected(g):
    assert g.find("신발전홍보팀") == []


def test_hint_lines_marks_ambiguous(g):
    lines = hint_lines(g.find("발전홍보팀과 대학원이"))
    assert "발전홍보팀 → Office of Public Affairs" in lines
    assert any(l.startswith("대학원 → (공식 영문명 미확정") for l in lines)


def test_hint_lines_dedupes(g):
    assert len(hint_lines(g.find("발전홍보팀, 발전홍보팀은"))) == 1
    assert len(unique_terms(g.find("발전홍보팀, 발전홍보팀은"))) == 1


def test_missing_official_names_detects_paraphrase(g):
    ms = g.find("발전홍보팀은 안내했다")
    assert missing_official_names(ms, "<p>The Office of Public Affairs announced.</p>") == []
    assert missing_official_names(ms, "The public relations team announced.")[0].ko == "발전홍보팀"
    # 영문명이 확정되지 않은 항목은 검사 대상이 아니다
    assert missing_official_names(g.find("대학원이"), "The graduate school") == []


def test_reloads_when_glossary_file_changes(tmp_path):
    p = tmp_path / "glossary.json"
    p.write_text(json.dumps({"meta": {"source_file": "a.xlsx"}, "entries": [
        {"ko": "가나다팀", "en": "Team A", "sources": [], "ambiguous": False, "alternatives": []}]}),
        encoding="utf-8")
    gl = Glossary(p)
    assert [m.en for m in gl.find("가나다팀이")] == ["Team A"]
    assert gl.source_file == "a.xlsx"
    p.write_text(json.dumps({"meta": {"source_file": "b.xlsx"}, "entries": [
        {"ko": "가나다팀", "en": "Team B", "sources": [], "ambiguous": False, "alternatives": []}]}),
        encoding="utf-8")
    os.utime(p, ns=(2_000_000_000_000_000_000, 2_000_000_000_000_000_000))  # 수정 시각 보장
    assert [m.en for m in gl.find("가나다팀이")] == ["Team B"]
    assert gl.source_file == "b.xlsx"


def test_department_suffixes_are_allowed(g):
    # 직제기구표는 '경영학', '국어국문학'으로 적혀 있지만 기사에는 '경영학부', '국어국문학과', '영미어문전공'으로 나온다
    for text, ko in [("경영학부 교수", "경영학"), ("국어국문학과는", "국어국문학"), ("영미어문전공 교수", "영미어문")]:
        assert [m.ko for m in g.find(text)] == [ko], text
    assert g.find("경영학부모임") == [] or [m.ko for m in g.find("경영학부모임")] == ["경영학"]  # 어떤 쪽이든 오류 없이 처리


def test_category_headings_are_not_matched_as_official_names(g):
    # '대학'(= Colleges)은 직제기구표의 분류 제목이다. 기사의 '대학 발전', '대학의 미래'는 일반 단어다.
    assert g.find("대학 발전의 주요 성과와 대학의 미래 비전") == []
    assert [m.ko for m in g.find("인문대학과 대학 교수")] == ["인문대학"]


def test_parenthesis_in_official_name_is_optional(g):
    ms = g.find("기술경영전문대학원 학생")
    assert ms[0].en == "Graduate School of MOT(Management of Technology)"
    assert missing_official_names(ms, "A student of the Graduate School of MOT.") == []
    assert missing_official_names(ms, "A student of the Graduate School of MOT (Management of Technology).") == []
    assert missing_official_names(ms, "A student of the technology management school.")[0].ko == "기술경영전문대학원"
