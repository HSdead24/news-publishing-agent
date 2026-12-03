"""담당자가 확인한 명칭: 저장 → 다음 기사부터 재사용."""
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from common.config import get_settings
from common.store import Store
from glossary.confirmed import ConfirmedTerms
from glossary.matcher import Glossary, hint_lines, merge_matches
from tests.test_api import Live, wait_job
from tests.test_translation import FakeProof, FakeTranslator, article_html, make_pipeline
from tests.test_translation import env  # noqa: F401  (pytest fixture)
from translation.base import Flag


@pytest.fixture
def svc(tmp_path):
    store = Store(tmp_path / "t.db")
    return ConfirmedTerms(store, Glossary()), store


# ═══ 저장·검증 ═════════════════════════════════════════════════════════
def test_save_list_update_and_delete(svc):
    c, _ = svc
    r = c.save("한국법학교수회", "Korean Association of Law Professors", article_id="551968")
    assert r["created"] is True and r["previous_en"] is None
    r = c.save("한국법학교수회", "Korea Law Professors Association")  # 같은 이름의 영문명을 바꾸면
    assert r["created"] is False and r["previous_en"] == "Korean Association of Law Professors"
    terms = c.list()
    assert [(t["term_ko"], t["en"], t["article_id"]) for t in terms] == \
        [("한국법학교수회", "Korea Law Professors Association", "551968")]  # 이전에 기록한 기사 번호는 유지
    assert c.delete("한국법학교수회") is True and c.delete("한국법학교수회") is False and c.list() == []


@pytest.mark.parametrize("term,en,msg", [("", "X", "모두 입력"), ("가", "", "모두 입력"), ("가" * 81, "X", "너무 깁니다"),
                                          ("가", "<b>X</b>", "HTML"), ("가", "a\nb", "줄바꿈")])
def test_invalid_input_is_refused(svc, term, en, msg):
    with pytest.raises(ValueError, match=msg):
        svc[0].save(term, en)


def test_official_glossary_names_cannot_be_overridden_but_ambiguous_ones_can(svc):
    c, _ = svc
    with pytest.raises(ValueError, match="직제기구표.*공식 영문명.*Office of Public Affairs"):
        c.save("발전홍보팀", "Public Relations Team")
    assert c.save("대학원", "Graduate School")["created"] is True  # 영문명이 둘 이상이라 확정되지 않은 항목은 담당자가 정한다


# ═══ 찾기·합치기 ═══════════════════════════════════════════════════════
def test_confirmed_terms_are_found_like_glossary_terms_and_hinted(svc):
    c, _ = svc
    c.save("한국법학교수회", "Korean Association of Law Professors")
    ms = c.find("한국법학교수회는 오늘 발표했다. 한국법학교수회장도 참석")
    assert [m.ko for m in ms] == ["한국법학교수회", "한국법학교수회"] and ms[0].sources == ["confirmed"]
    g = Glossary()
    hints = hint_lines(merge_matches(g.find("발전홍보팀과 한국법학교수회가"), c.find("발전홍보팀과 한국법학교수회가")))
    assert hints == ["발전홍보팀 → Office of Public Affairs",
                     "한국법학교수회 → Korean Association of Law Professors (담당자가 이전에 확인한 명칭)"]


def test_official_glossary_wins_overlap_but_confirmed_overrides_ambiguous(svc):
    c, _ = svc
    c.save("대학원", "Graduate School")
    g = Glossary()
    merged = merge_matches(g.find("본교 대학원이 발표했다"), c.find("본교 대학원이 발표했다"))
    assert [(m.ko, m.en, m.ambiguous) for m in merged] == [("대학원", "Graduate School", False)]


# ═══ 번역 파이프라인에서의 재사용 ═══════════════════════════════════════
def test_confirmed_name_is_sent_as_a_hint_and_not_asked_again(env):
    art = article_html("<p>한국법학교수회가 임지봉 교수를 회장으로 선출했다.</p>")
    flags = [Flag("한국법학교수회", "Korea Law Professors Association")]
    t = FakeTranslator(fn=lambda s: "The Korea Law Professors Association elected the professor.", flags=flags)
    p, store = make_pipeline(env, t, FakeProof(flags=flags))
    d = p.run(art)
    assert [i.term_ko for i in d.confirm_items] == ["한국법학교수회"]  # 처음에는 담당자가 확인해야 한다
    ConfirmedTerms(store, Glossary()).save("한국법학교수회", "Korean Association of Law Professors")

    art2 = article_html("<p>한국법학교수회가 성명을 냈다.</p>", aid="900002")
    t2 = FakeTranslator(fn=lambda s: "The Korean Association of Law Professors issued a statement.", flags=flags)
    d2 = make_pipeline(env, t2, FakeProof(flags=flags))[0].run(art2)
    assert "한국법학교수회 → Korean Association of Law Professors (담당자가 이전에 확인한 명칭)" in t2.calls[0][2]
    assert d2.confirm_items == []  # 이미 확인한 이름이라 다시 묻지 않는다


def test_a_translation_that_ignores_the_confirmed_name_is_reported(env):
    p, store = make_pipeline(env, FakeTranslator(fn=lambda s: "The law professors' group issued a statement."), FakeProof(flags=[]))
    ConfirmedTerms(store, Glossary()).save("한국법학교수회", "Korean Association of Law Professors")
    d = p.run(article_html("<p>한국법학교수회가 성명을 냈다.</p>"))
    assert [(i.term_ko, i.reason, i.candidates) for i in d.confirm_items] == \
        [("한국법학교수회", "model_generated", ["Korean Association of Law Professors"])]


def test_resolving_the_ambiguous_term_once_stops_it_from_being_flagged_again(env):
    p, store = make_pipeline(env, FakeTranslator(fn=lambda s: "Sogang's graduate school announced."), FakeProof(flags=[]))
    art = article_html("<p>본교 대학원이 발표했다.</p>")
    assert [i.reason for i in p.run(art).confirm_items] == ["ambiguous"]
    ConfirmedTerms(store, Glossary()).save("대학원", "Graduate School")
    p2, _ = make_pipeline(env, FakeTranslator(fn=lambda s: "Sogang's Graduate School announced."), FakeProof(flags=[]))
    assert p2.run(art, force=True).confirm_items == []


# ═══ API ═════════════════════════════════════════════════════════════════
@pytest.fixture
def live(tmp_path):
    l = Live(tmp_path)
    with TestClient(create_app(services=l.svc)) as c:
        l.client = c
        yield l


def test_api_save_list_update_delete(live):
    c = live.client
    assert c.get("/confirmed-terms").json() == {"count": 0, "terms": []}
    r = c.post("/confirmed-terms", json={"term_ko": "한국법학교수회", "en": "Korean Association of Law Professors",
                                         "article_id": "551968"})
    assert r.status_code == 200 and r.json()["created"] is True
    r = c.post("/confirmed-terms", json={"term_ko": "한국법학교수회", "en": "Korea Association of Law Professors"})
    assert r.json()["previous_en"] == "Korean Association of Law Professors"
    listed = c.get("/confirmed-terms").json()
    assert listed["count"] == 1 and listed["terms"][0]["en"] == "Korea Association of Law Professors"
    assert c.delete("/confirmed-terms", params={"term_ko": "한국법학교수회"}).json()["deleted"] is True
    gone = c.delete("/confirmed-terms", params={"term_ko": "한국법학교수회"})
    assert gone.status_code == 404 and gone.json()["error"]["kind"] == "not_found"


def test_api_refuses_official_names_with_a_readable_message(live):
    r = live.client.post("/confirmed-terms", json={"term_ko": "발전홍보팀", "en": "PR Team"})
    assert r.status_code == 422 and r.json()["error"]["kind"] == "validation"
    assert "직제기구표" in r.json()["error"]["message"] and "Office of Public Affairs" in r.json()["error"]["message"]


def test_draft_marks_names_that_are_in_the_official_table(live):
    live.site.add(551959, "20261201111619", 143, "뉴스 기사")
    wait_job(live.client, live.client.post("/articles/551959/translate").json()["job_id"])
    draft = live.store.get_stage("551959", "draft")
    draft["confirm_items"] = [
        {"id": f"c{i}", "term_ko": term, "reason": "model_generated", "candidates": [], "label": ""}
        for i, term in enumerate(("발전홍보팀", "대학원", "한국법학교수회"), 1)]
    live.store.save_stage("551959", "draft", draft)
    items = live.client.get("/articles/551959/draft").json()["confirm_items"]
    # 영문명이 둘 이상인 '대학원'은 담당자가 정해 저장할 수 있는 이름이다
    assert [i["official_en"] for i in items] == ["Office of Public Affairs", None, None]
    assert "official_en" not in live.store.get_stage("551959", "draft")["confirm_items"][0]


def test_api_saved_name_reaches_the_next_translation_as_a_hint(live):
    live.site.add(551959, "20261201111619", 143, "뉴스 기사")
    live.client.post("/confirmed-terms", json={"term_ko": "K-MOOC", "en": "K-MOOC (Korean Massive Open Online Course)"})
    wait_job(live.client, live.client.post("/articles/551959/translate").json()["job_id"])
    hints = live.translator.calls[0][2]
    assert "K-MOOC → K-MOOC (Korean Massive Open Online Course) (담당자가 이전에 확인한 명칭)" in hints


def test_sample_mode_has_the_same_endpoints(tmp_path):
    s = replace(get_settings(), api_mode="sample", watch_enabled=False, data_dir=tmp_path, sample_step_seconds=0)
    with TestClient(create_app(settings=s)) as c:
        assert c.get("/confirmed-terms").json()["count"] == 1
        assert c.post("/confirmed-terms", json={"term_ko": "서울대학교", "en": "Seoul National University"}).json()["created"]
        assert c.get("/confirmed-terms").json()["count"] == 2
        assert c.delete("/confirmed-terms", params={"term_ko": "서울대학교"}).json()["deleted"]
        assert c.delete("/confirmed-terms", params={"term_ko": "없는이름"}).status_code == 404
        assert c.get("/confirmed-terms").headers["x-gy-mode"] == "sample"
