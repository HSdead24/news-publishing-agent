"""서강대 공식 홈페이지의 건물 영문명(출처 주소가 있는 목록): 번역 힌트와, 틀린 번역의 확인 항목."""
import json

from glossary.buildings import CampusBuildings
from glossary.confirmed import ConfirmedTerms
from glossary.matcher import Glossary, hint_lines, merge_matches
from tests.test_translation import FakeProof, FakeTranslator, article_html, make_pipeline
from tests.test_translation import env  # noqa: F401  (pytest fixture)
from translation.base import Flag

CAMPUS_URL = "https://www.sogang.ac.kr/en/campus/guide/information"


def test_building_list_pairs_korean_names_with_official_english_names_and_a_source():
    b = CampusBuildings()
    ms = b.find("본교는 마태오관 9층 리셉션홀에서 행사를 열었다. 정하상관과 다산관은 인접해 있다.")
    assert [(m.ko, m.en) for m in ms] == [("마태오관", "Matthew Hall"), ("정하상관", "Jeong Hasang Hall"), ("다산관", "Dasan Hall")]
    assert all(m.sources == [CAMPUS_URL] for m in ms)
    data = json.loads(b.path.read_text(encoding="utf-8"))
    assert data["meta"]["source_en"] == CAMPUS_URL and all(e["evidence"] for e in data["entries"])  # 모든 짝에 근거가 있다


def test_hints_say_where_the_building_name_comes_from():
    g, b = Glossary(), CampusBuildings()
    text = "마태오관에서 발전홍보팀이 행사를 열었다"
    hints = hint_lines(merge_matches(g.find(text), [], b.find(text)))
    assert hints == ["마태오관 → Matthew Hall (서강대 공식 홈페이지의 캠퍼스 안내)", "발전홍보팀 → Office of Public Affairs"] or \
        sorted(hints) == sorted(["마태오관 → Matthew Hall (서강대 공식 홈페이지의 캠퍼스 안내)", "발전홍보팀 → Office of Public Affairs"])


def test_priority_is_org_chart_then_confirmed_then_buildings(tmp_path):
    from common.store import Store
    g, b = Glossary(), CampusBuildings()
    c = ConfirmedTerms(Store(tmp_path / "t.db"), g)
    c.save("마태오관", "Matthew Hall (MA Hall)")  # 담당자가 정한 것이 건물 목록보다 우선한다
    ms = merge_matches(g.find("마태오관"), c.find("마태오관"), b.find("마태오관"))
    assert [(m.en, m.sources) for m in ms] == [("Matthew Hall (MA Hall)", ["confirmed"])]


def test_wrong_building_name_is_reported_with_the_official_name_and_its_source(env):
    # 실제 시험에서 모델이 '마태오관'을 Matteo Ricci Hall로 지어냈다. 공식 영문명은 Matthew Hall이다.
    art = article_html("<p>본교는 마태오관 9층 리셉션홀에서 행사를 개최했다.</p>")
    flags = [Flag("마태오관 9층 리셉션홀", "Reception Hall on the 9th floor of the Matteo Ricci Hall")]
    t = FakeTranslator(fn=lambda s: "The university held the event at the Reception Hall on the 9th floor of the Matteo Ricci Hall.",
                       flags=flags)
    d = make_pipeline(env, t, FakeProof(flags=flags))[0].run(art)
    assert "마태오관 → Matthew Hall (서강대 공식 홈페이지의 캠퍼스 안내)" in t.calls[0][2]  # 모델에게 공식명을 알려 줬다
    assert [(i.term_ko, i.reason, i.candidates, i.source_url) for i in d.confirm_items] == \
        [("마태오관", "model_generated", ["Matthew Hall"], CAMPUS_URL)]  # 모델이 보고한 장소 구절은 따로 올리지 않는다


def test_correct_building_name_needs_no_confirmation(env):
    art = article_html("<p>본교는 마태오관 9층 리셉션홀에서 행사를 개최했다.</p>")
    flags = [Flag("마태오관", "Matthew Hall")]
    t = FakeTranslator(fn=lambda s: "The university held the event at the reception hall on the 9th floor of Matthew Hall.", flags=flags)
    assert make_pipeline(env, t, FakeProof(flags=flags))[0].run(art).confirm_items == []


def test_missing_building_file_does_not_break_translation(tmp_path):
    assert CampusBuildings(tmp_path / "none.json").find("마태오관") == []
