import pytest

from tests.test_translation import FakeProof, FakeTranslator, article_from, env, make_pipeline  # noqa: F401
from translation.base import TranslateError, converted_numbers


def test_korean_units_are_converted_before_flagging_numbers():
    # 실제 사례(551958): 3,000만 원 → 30 million won
    assert converted_numbers("3,000만 원", "30 million won") == {"3000"}
    assert converted_numbers("9천만 원", "KRW 90 million") == {"9"}
    assert converted_numbers("1.5억 원", "150 million won") == {"1.5"}
    assert converted_numbers("10만 명", "100,000 people") == {"10"}
    assert converted_numbers("3,000만 원", "35 million won") == set()  # 값이 다르면 그대로 메모


def test_failed_proofread_falls_back_to_first_translation_with_notice(env):
    art = article_from("detail_551968_people_trimmed.json")
    bad = FakeProof(fail=TranslateError("bad_output", "교정 결과가 형식 검사를 통과하지 못했습니다"))
    p, store = make_pipeline(env, FakeTranslator(), bad)
    store.upsert_article(art.article_id, art.url, "people", "2026-12-01", art.title_ko)
    d = p.run(art)
    assert d.proofread == "failed" and d.title_en == "EN title" and "EN[" in d.body_en
    assert d.notices and "1차 번역만 반영" in d.notices[0]
    assert store.get_article(art.article_id)["status"] == "translated"
    # 1차 번역은 저장되어 있고, 교정만 다시 할 수 있다(번역은 다시 부르지 않는다)
    assert store.get_stage(art.article_id, "translate") is not None and store.get_stage(art.article_id, "proofread") is None
    p.proofreader = FakeProof()
    d2 = p.run(art, redo_proofread=True)
    assert d2.proofread == "done" and not d2.notices and " ok" in d2.body_en
    assert store.get_article(art.article_id)["status"] == "proofread"


def test_redo_proofread_keeps_first_translation(env):
    art = article_from("detail_551968_people_trimmed.json")
    t, good = FakeTranslator(), FakeProof()
    p, store = make_pipeline(env, t, good)
    p.run(art)
    p.run(art, redo_proofread=True)
    assert len(t.calls) == 1 and good.calls == 2


def test_other_proofread_errors_still_stop_the_job(env):
    art = article_from("detail_551968_people_trimmed.json")
    p, _ = make_pipeline(env, FakeTranslator(), FakeProof(fail=TranslateError("auth", "키가 올바르지 않습니다")))
    with pytest.raises(TranslateError) as e:
        p.run(art)
    assert e.value.kind == "auth"


def test_skipped_proofread_is_marked(env):
    art = article_from("detail_551968_people_trimmed.json")
    p, _ = make_pipeline(env, FakeTranslator(), None)
    assert p.run(art).proofread == "skipped"


def test_numbers_are_compared_by_value_not_by_characters():
    from translation.base import check_segments, english_values
    from translation.segments import Segment

    def notes(ko, en):
        return check_segments([Segment("s1", ko)], {"s1": en})[1]

    # 표기가 달라도 값이 같으면 통과
    assert not notes("3개 학과가 참여했다.", "Three departments took part.")
    assert not notes("35개 학과가 참여했다.", "Thirty-five departments took part.")
    assert not notes("100명이 참석했다.", "One hundred people attended.")
    assert not notes("2,000명이 참석했다.", "Two thousand people attended.")
    assert not notes("120명이 참석했다.", "One hundred and twenty people attended.")
    # 글자가 겹쳐도 값이 다르면 메모(이전에는 통과하던 오역)
    assert notes("3개 학과가 참여했다.", "Four departments took part in 2023.")
    assert notes("15명이 참석했다.", "150 people attended.")
    assert notes("30개 학과가 참여했다.", "Three departments took part.")
    # 연속된 두 숫자는 합치지 않는다
    assert {2.0, 3.0} <= english_values("two three")
    assert 5.0 not in english_values("two three")


def test_korean_numerals_with_counters_are_checked_and_look_alikes_are_not():
    from translation.base import check_segments, korean_numbers
    from translation.segments import Segment

    def notes(ko, en):
        return check_segments([Segment("s1", ko)], {"s1": en})[1]

    # 한글 숫자도 값을 비교한다
    assert notes("세 명이 참석했다.", "Five people attended.")
    assert not notes("세 명이 참석했다.", "Three people attended.")
    assert notes("두 팀이 우승했다.", "Four teams won.")
    assert notes("삼 학년 학생이 참여했다.", "A fifth-year student took part.")
    assert not notes("세 번째 행사다.", "This is the third event.")
    assert not notes("두 번 수상했다.", "He won twice.")
    assert not notes("한 교수가 말했다.", "A professor said.")  # 한 → a
    assert notes("한 교수가 말했다.", "Four professors said.")
    assert not notes("스무 명이 왔다.", "Twenty people came.")
    # 숫자가 아닌 말은 숫자로 보지 않는다
    for text in ("하나은행이 후원했다.", "한편, 행사가 열렸다.", "이번 행사", "대한 개선안", "이 회의에서", "일 년 동안", "한국 대학"):
        assert korean_numbers(text) == [], text
    assert [(v) for _, v, _ in korean_numbers("이십삼 학년")] == [23]


def test_english_pronoun_one_is_not_a_number():
    from translation.base import check_segments, english_values
    from translation.segments import Segment

    def notes(ko, en):
        return check_segments([Segment("s1", ko)], {"s1": en})[1]

    assert notes("교수 1명이 참석했다.", "No one attended.")
    assert notes("교수 1명이 참석했다.", "The one who came was Professor Kim.")
    assert not notes("교수 1명이 참석했다.", "A professor attended.")  # a/an 허용
    assert not notes("교수 1명이 참석했다.", "One professor attended.")
    assert not notes("학생 1명이 참석했다.", "One of the students attended.")
    assert 1.0 not in english_values("They helped one another.")
    assert 100.0 in english_values("a hundred people") and 100.0 in english_values("the one hundred people")
