import json

import pytest

from glossary.errors import GlossaryError
from glossary.people import PeopleDirectory


def test_president_name_applies_only_next_to_the_title():
    p = PeopleDirectory()
    assert [m.en for m in p.find("심종혁 총장은 축사에서")] == ["Sim Jong-hyeok"]
    assert [m.en for m in p.find("총장 심종혁이 참석했다")] == ["Sim Jong-hyeok"]
    # 직함이 없으면 동명이인일 수 있어 적용하지 않는다
    assert p.find("경영학과 심종혁 교수가 수상했다") == []
    # 부총장은 다른 직함이다
    assert p.find("심종혁 부총장") == []


def test_match_carries_source_for_hint_and_confirm():
    m = PeopleDirectory().find("심종혁 총장")[0]
    assert m.sources and m.sources[0].startswith("https://www.sogang.ac.kr/en/")
    assert "영문 사이트" in m.note


def test_missing_file_is_fine_and_broken_file_is_explained(tmp_path):
    assert PeopleDirectory(tmp_path / "none.json").find("심종혁 총장") == []
    bad = tmp_path / "people.json"
    bad.write_text("{not json", encoding="utf-8")
    with pytest.raises(GlossaryError):
        PeopleDirectory(bad).find("x")


def test_pipeline_hint_uses_person_entry(tmp_path):
    f = tmp_path / "people.json"
    f.write_text(json.dumps({"meta": {"source_en": "https://x/"}, "entries": [
        {"ko": "홍길동", "en": "Hong Gil-dong", "context": "교수", "note": "근거"}]}), encoding="utf-8")
    assert PeopleDirectory(f).find("홍길동 교수")[0].en == "Hong Gil-dong"
