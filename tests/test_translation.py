import json
import re
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from collector.parser import parse_detail
from common.config import get_settings
from common.models import CollectedArticle, Draft
from common.store import Store
from glossary.matcher import Glossary
from translation.base import BatchResult, Flag, TranslateError, check_segments, make_batches
from translation.chat_backends import AnthropicChat, OpenAICompatChat
from translation.factory import make_proofreader
from translation.proofread_step import Proofreader
from translation.translate_step import Translator
from translation.pipeline import TranslationPipeline
from translation.segments import BodyDoc, Segment, sanitize_inline

FIX = Path(__file__).parent / "fixtures"


def article_from(fixture) -> CollectedArticle:
    return parse_detail(json.loads((FIX / fixture).read_text(encoding="utf-8"))["data"])


def article_html(html, aid="900001") -> CollectedArticle:
    return CollectedArticle.model_validate({
        "article_id": aid, "url": "u", "board": "news", "title_ko": "제목", "published_at": "2026-12-01T10:00:00+09:00",
        "body_html": html, "photos": []})


# --- 문단 분해·조립 ------------------------------------------------
def test_segments_roundtrip_and_targets():
    a = article_from("detail_551876_research_trimmed.json")
    doc = BodyDoc(a.body_html)
    assert doc.render({}) == a.body_html
    ids = [s.id for s in doc.segments]
    assert ids == [f"s{i}" for i in range(1, len(ids) + 1)]
    assert set(doc.captions()) == {"p1", "p2"}  # 캡션도 번역 대상 문단이다


def test_render_replaces_only_text_and_keeps_figures():
    a = article_from("detail_551968_people_trimmed.json")
    doc = BodyDoc(a.body_html)
    out = doc.render({s.id: f"EN {s.id}" for s in doc.segments})
    assert out.count("<figure") == 2
    assert 'src="https://www.sogang.ac.kr/dataview/board/610/f8f7a35d-1eda-419f-992c-773d2a96f9a1.jpg"' in out
    assert "<figcaption>EN s3</figcaption>" in out


def test_sanitize_inline_keeps_only_safe_tags():
    assert sanitize_inline("A &amp; <b>B</b> <script>x</script><a href='javascript:1'>l</a> "
                           "<a href='https://x.y/?a=1&b=2'>m</a>") == \
        'A &amp; <strong>B</strong> l <a href="https://x.y/?a=1&amp;b=2">m</a>'


# --- 응답 검사·묶음 ------------------------------------------------
def test_check_segments_errors_and_notes():
    src = [Segment("s1", '<a href="https://a.b">링크</a> 195명'), Segment("s2", "둘째")]
    errors, notes = check_segments(src, {"s1": "link, 20 people"})
    assert any("s2" in e for e in errors) and any("href" in e for e in errors)
    assert any("195" in n for n in notes)
    errors, notes = check_segments(src, {"s1": '<a href="https://a.b">link</a> 195', "s2": "second"})
    assert errors == [] and notes == []
    assert check_segments(src, {"s1": "x", "s2": "y", "s9": "z"})[0]  # 원문에 없는 번호


def test_make_batches_splits_by_size():
    segs = [Segment(f"s{i}", "가" * 400) for i in range(1, 7)]
    batches = make_batches(segs, budget_chars=1000)
    assert [len(b) for b in batches] == [2, 2, 2]
    assert make_batches([Segment("s1", "가" * 5000)], 1000) == [[Segment("s1", "가" * 5000)]]


# --- Claude 단계 --------------------------------------------------
def article_payload(kwargs):
    content = kwargs["messages"][0]["content"] if "system" in kwargs and kwargs["messages"] else ""
    return json.loads(re.search(r"<article>\n(.*)\n</article>", content, re.S).group(1))


class FakeClaude:
    def __init__(self, respond):
        self.respond, self.calls = respond, []
        self.messages = self

    def create(self, **kw):
        self.calls.append(kw)
        out = self.respond(kw, len(self.calls))
        if isinstance(out, Exception):
            raise out
        thinking = SimpleNamespace(type="thinking", thinking="")  # 최신 모델은 답 앞에 추론 블록을 붙인다
        text = SimpleNamespace(type="text", text=out if isinstance(out, str) else json.dumps(out, ensure_ascii=False))
        return SimpleNamespace(content=[thinking, text], stop_reason="end_turn")


def good(kw, n):
    p = article_payload(kw)
    return {"title": "EN " + p["title"], "segments": [{"id": s["id"], "text": "EN " + s["ko"]} for s in p["segments"]],
            "flagged_terms": []}


SEGS = [Segment("s1", "<strong>첫째</strong>"), Segment("s2", "둘째")]


def test_claude_request_shape_and_result():
    fake = FakeClaude(good)
    res = Translator(AnthropicChat(fake, "claude-sonnet-5-5")).translate("제목", SEGS, ["발전홍보팀 → Office of Public Affairs"])
    call = fake.calls[0]
    assert call["model"] == "claude-sonnet-5-5"
    # Sonnet 5.5 등은 도구 강제 호출을 400으로 거부하므로 구조화 출력을 쓴다
    assert "tool_choice" not in call and "tools" not in call
    fmt = call["output_config"]["format"]
    assert fmt["type"] == "json_schema" and fmt["schema"]["additionalProperties"] is False
    assert "발전홍보팀 → Office of Public Affairs" in call["messages"][0]["content"]
    # 공식 영문명은 그대로 쓰고, 영문명이 불확실한 것은 임의로 정하지 말고 보고하라는 지시가 들어 있다
    assert "EXACTLY" in call["system"] and "flagged_terms" in call["system"] and "UC Berkeley" in call["system"]
    assert res.title == "EN 제목" and res.segments["s1"] == "EN <strong>첫째</strong>"


def test_claude_retries_with_feedback_when_segment_missing():
    def respond(kw, n):
        d = good(kw, n)
        if n == 1:
            d["segments"] = d["segments"][:1]
        return d

    fake = FakeClaude(respond)
    res = Translator(AnthropicChat(fake, "m")).translate("제목", SEGS, [])
    assert len(fake.calls) == 2 and set(res.segments) == {"s1", "s2"}
    assert "s2" in fake.calls[1]["messages"][-1]["content"]  # 무엇이 틀렸는지 알려 줬다


@pytest.mark.parametrize("answer", ["", "not json", "[1]", '{"title": "cut'])
def test_claude_answer_that_is_not_a_json_object_is_bad_output(answer):
    with pytest.raises(TranslateError) as e:
        Translator(AnthropicChat(FakeClaude(lambda kw, n: answer), "m")).translate("제목", SEGS, [])
    assert e.value.kind == "bad_output"


def test_claude_refusal_is_reported():
    client = FakeClaude(good)
    client.create = lambda **kw: SimpleNamespace(content=[], stop_reason="refusal")
    with pytest.raises(TranslateError) as e:
        Translator(AnthropicChat(client, "m")).translate("제목", SEGS, [])
    assert e.value.kind == "bad_output" and "거부" in str(e.value)


def test_claude_gives_up_after_three_bad_answers():
    fake = FakeClaude(lambda kw, n: {"title": "t", "segments": [], "flagged_terms": []})
    with pytest.raises(TranslateError) as e:
        Translator(AnthropicChat(fake, "m")).translate("제목", SEGS, [])
    assert e.value.kind == "bad_output" and len(fake.calls) == 3


def test_claude_api_errors_become_readable_messages():
    class RateLimitError(Exception):
        pass

    class AuthenticationError(Exception):
        pass

    with pytest.raises(TranslateError) as e:
        Translator(AnthropicChat(FakeClaude(lambda kw, n: RateLimitError("429")), "m")).translate("제목", SEGS, [])
    assert e.value.kind == "rate_limit" and "한도" in str(e.value)
    with pytest.raises(TranslateError) as e:
        Translator(AnthropicChat(FakeClaude(lambda kw, n: AuthenticationError("401")), "m")).translate("제목", SEGS, [])
    assert e.value.kind == "auth" and ".env" in str(e.value)


def test_claude_truncated_output_is_reported():
    fake = FakeClaude(good)
    fake.create = lambda **kw: SimpleNamespace(content=[], stop_reason="max_tokens")
    with pytest.raises(TranslateError) as e:
        Translator(AnthropicChat(fake, "m")).translate("제목", SEGS, [])
    assert e.value.kind == "too_long"


# --- ChatGPT 단계 -------------------------------------------------
class FakeOpenAI:
    def __init__(self, respond):
        self.respond, self.calls = respond, []
        self.chat = SimpleNamespace(completions=self)

    def create(self, **kw):
        self.calls.append(kw)
        out = self.respond(kw, len(self.calls))
        msg = SimpleNamespace(content=json.dumps(out, ensure_ascii=False), refusal=None)
        return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="stop")])


def test_gpt_proofread_returns_corrected_text_and_notes():
    def respond(kw, n):
        p = json.loads(re.search(r"<article>\n(.*)\n</article>", kw["messages"][1]["content"], re.S).group(1))
        return {"title": p["title"]["en"] + "!", "segments": [{"id": s["id"], "text": s["en"] + "!"} for s in p["segments"]],
                "changes": [{"id": "s2", "note": "오역 수정"}], "flagged_terms": [{"term_ko": "가", "tentative_en": "A"}]}

    fake = FakeOpenAI(respond)
    pairs = [(SEGS[0], "<strong>First</strong>"), (SEGS[1], "Second")]
    res = Proofreader(OpenAICompatChat(fake, "my-model")).proofread("제목", "Title", pairs, [], [])
    call = fake.calls[0]
    assert call["model"] == "my-model" and call["response_format"]["json_schema"]["strict"] is True
    assert res.segments["s2"] == "Second!" and res.title == "Title!"
    assert res.flagged == [Flag("가", "A")]
    assert "s2: 오역 수정" in res.notes


def test_gpt_missing_model_name_is_a_config_error(monkeypatch):
    from common.config import ConfigError
    monkeypatch.setenv("OPENAI_API_KEY", "x")
    monkeypatch.setenv("OPENAI_MODEL", "")
    with pytest.raises(ConfigError) as e:
        make_proofreader(replace(get_settings(), proofread_provider="openai", openai_api_key="x", openai_model=""))
    assert "OPENAI_MODEL" in str(e.value)


# --- 파이프라인 ---------------------------------------------------
class FakeTranslator:
    model = "fake-claude"

    def __init__(self, fn=None, flags=None):
        self.calls, self.flags, self.fn = [], flags or [], fn

    def translate(self, title_ko, segments, hints):
        self.calls.append((title_ko, [s.id for s in segments], hints))
        text = self.fn or (lambda s: f"EN[{s.id}] " + ("Law School " if "법학전문대학원" in s.html else ""))
        return BatchResult(title="EN title", segments={s.id: text(s) for s in segments}, flagged=list(self.flags))


class FakeProof:
    model = "fake-gpt"

    def __init__(self, fail=None, flags=None):
        self.calls, self.fail, self.flags = 0, fail, flags

    def proofread(self, title_ko, title_en, pairs, hints, flagged):
        self.calls += 1
        if self.fail:
            raise self.fail
        return BatchResult(title=title_en, segments={s.id: en + " ok" for s, en in pairs},
                           flagged=[Flag(**f) for f in flagged] if self.flags is None else self.flags,
                           notes=["s1: 수정"])


@pytest.fixture
def env(tmp_path):
    settings = replace(get_settings(), data_dir=tmp_path)
    store = Store(tmp_path / "t.db")
    return settings, store


def make_pipeline(env, translator, proof, **kw):
    settings, store = env
    return TranslationPipeline(translator, proof, store, Glossary(), settings, **kw), store


def test_pipeline_builds_draft_with_structure_and_captions(env):
    art = article_from("detail_551968_people_trimmed.json")
    p, store = make_pipeline(env, FakeTranslator(), FakeProof())
    store.upsert_article(art.article_id, art.url, "people", "2026-12-01", art.title_ko)
    d = p.run(art)
    Draft.model_validate(d.model_dump(mode="json"))
    assert d.title_en == "EN title" and d.title_ko == "한국법학교수회 제18대 회장 선출"
    assert d.body_ko == art.body_html
    assert d.body_en.count("<figure") == 2 and d.body_en.count("<img") == 2
    for ph in d.photos:
        assert ph.source_url in d.body_en
    assert d.photos[0].caption_en.startswith("EN[") and d.photos[0].caption_ko == "법학전문대학원 임지봉 교수"
    assert d.glossary_source == "직제기구표_20261007.xlsx"
    assert store.get_article(art.article_id)["status"] == "proofread"
    assert d.confirm_items == []  # 법학전문대학원 → Law School 이 지켜졌고 보고된 미확정 항목도 없음


def test_pipeline_sends_glossary_hints_for_terms_in_article(env):
    art = article_from("detail_551968_people_trimmed.json")
    t = FakeTranslator()
    make_pipeline(env, t, FakeProof())[0].run(art)
    assert "법학전문대학원 → Law School" in t.calls[0][2]


def test_unknown_internal_unit_is_marked_and_listed(env):
    art = article_html("<p>본교 신설센터가 대학원과 협약했다.</p>")
    t = FakeTranslator(fn=lambda s: "The New Unit signed with the Graduate School.",
                       flags=[Flag("신설센터", "New Unit")])
    p, _ = make_pipeline(env, t, FakeProof(flags=[Flag("신설센터", "New Unit"), Flag("대학원", "Graduate School")]))
    d = p.run(art)
    by = {i.term_ko: i for i in d.confirm_items}
    assert by["신설센터"].reason == "not_in_glossary" and by["신설센터"].candidates == ["New Unit"]
    assert by["대학원"].reason == "ambiguous" and by["대학원"].candidates == ["Graduate Schools", "Graduate School"]
    cid = by["신설센터"].id
    assert f'<mark data-confirm-id="{cid}">New Unit</mark>' in d.body_en
    assert f'<mark data-confirm-id="{by["대학원"].id}">Graduate School</mark>' in d.body_en


def test_ambiguous_term_is_listed_only_when_it_refers_to_sogang(env):
    # 영문명이 둘 이상인 '대학원'은 서강대를 가리킬 때만 확인 대상이다.
    # 서울대 '동 대학원'처럼 모델이 보고하지 않은 일반 언급은 올리지 않는다(담당자 부담)
    generic = article_html("<p>서울대학교를 졸업하고 동 대학원에서 학위를 받았다.</p>")
    p, _ = make_pipeline(env, FakeTranslator(fn=lambda s: "He graduated from Seoul National University and earned a degree "
                                                          "at its graduate school."), FakeProof(flags=[]))
    assert p.run(generic).confirm_items == []
    # 바로 앞에 '본교'가 붙으면 서강대를 가리키는 것이 분명하므로 모델이 보고하지 않아도 올린다(본문 표시는 위치를 알 수 없어 없음)
    sogang = article_html("<p>본교 대학원이 발표했다.</p>", aid="900002")
    p2, _ = make_pipeline(env, FakeTranslator(fn=lambda s: "Sogang's graduate school announced."), FakeProof(flags=[]))
    d = p2.run(sogang)
    assert [(i.term_ko, i.reason) for i in d.confirm_items] == [("대학원", "ambiguous")]
    assert "<mark" not in d.body_en


def test_bogus_or_known_flags_are_dropped(env):
    art = article_html("<p>법학전문대학원 교수가 말했다.</p>")
    flags = [Flag("없는용어", "X"), Flag("법학전문대학원", "Law School")]
    p, _ = make_pipeline(env, FakeTranslator(fn=lambda s: "A Law School professor said."), FakeProof(flags=flags))
    assert p.run(art).confirm_items == []


def test_changed_official_name_is_reported_as_model_generated(env):
    art = article_html("<p>발전홍보팀이 안내했다.</p>")
    p, _ = make_pipeline(env, FakeTranslator(fn=lambda s: "The PR team announced."), FakeProof(flags=[]))
    d = p.run(art)
    assert [(i.term_ko, i.reason, i.candidates) for i in d.confirm_items] == \
        [("발전홍보팀", "model_generated", ["Office of Public Affairs"])]
    ok = TranslationPipeline(FakeTranslator(fn=lambda s: "The Office of Public Affairs announced."), FakeProof(flags=[]),
                             env[1], Glossary(), env[0]).run(art, force=True)
    assert ok.confirm_items == []


def test_ampersand_vs_and_in_official_name_is_not_a_problem(env):
    art = article_html("<p>교수학습센터가 개최했다.</p>")
    p, _ = make_pipeline(env, FakeTranslator(fn=lambda s: "The Center for Teaching and Learning held it."),
                         FakeProof(flags=[]))
    assert p.run(art).confirm_items == []


def test_stage_results_are_reused_and_force_reruns(env):
    art = article_from("detail_551968_people_trimmed.json")
    t, pr = FakeTranslator(), FakeProof()
    p, _ = make_pipeline(env, t, pr)
    p.run(art)
    p.run(art)
    assert len(t.calls) == 1 and pr.calls == 1
    p.run(art, force=True)
    assert len(t.calls) == 2 and pr.calls == 2


def test_resume_from_failed_proofread_keeps_translation(env):
    art = article_from("detail_551968_people_trimmed.json")
    t = FakeTranslator()
    p, store = make_pipeline(env, t, FakeProof(fail=TranslateError("rate_limit", "한도")))
    with pytest.raises(TranslateError):
        p.run(art)
    assert store.get_stage(art.article_id, "translate") is not None
    assert store.get_stage(art.article_id, "proofread") is None
    p2, _ = make_pipeline(env, t, FakeProof())
    d = p2.run(art)
    assert len(t.calls) == 1  # 번역은 다시 하지 않았다
    assert d.body_en.endswith("</figure>") and " ok" in d.body_en


def test_long_article_is_translated_in_batches_and_merged(env):
    art = article_html("".join(f"<p>문단 {i} " + "가" * 300 + "</p>" for i in range(1, 8)))
    t = FakeTranslator()
    p, _ = make_pipeline(env, t, FakeProof(), batch_chars=700)
    d = p.run(art)
    assert len(t.calls) > 1
    assert d.body_en.count("<p>") == 7


def test_translation_only_mode_sets_translated_status(env):
    art = article_html("<p>본문</p>")
    p, store = make_pipeline(env, FakeTranslator(), None)
    store.upsert_article(art.article_id, art.url, "news", "2026-12-01", art.title_ko)
    p.run(art)
    assert store.get_article(art.article_id)["status"] == "translated"


def test_title_with_flagged_term_gets_mark(env):
    art = article_html("<p>신설센터 소식</p>")
    art.title_ko = "신설센터 개소"
    t = FakeTranslator(fn=lambda s: "News of New Unit", flags=[Flag("신설센터", "New Unit")])
    t_title = BatchResult(title="New Unit Opens", segments={"s1": "News of New Unit"}, flagged=[Flag("신설센터", "New Unit")])
    t.translate = lambda title_ko, segments, hints: t_title
    p, _ = make_pipeline(env, t, FakeProof(flags=[Flag("신설센터", "New Unit")]))
    d = p.run(art)
    assert d.title_en == '<mark data-confirm-id="c1">New Unit</mark> Opens'


def test_department_names_with_suffix_are_covered_by_glossary_entry(env):
    # 직제기구표에는 '국어국문학'(과 없음)으로 있다. 기사의 '국어국문학과', '경영학부'는 용어표에 있는 것으로 본다.
    art = article_html("<p>국어국문학과와 경영학부, 교육문화연계전공 교수가 참석했다.</p>")
    flags = [Flag("국어국문학과", "Department of Korean Language and Literature"),
             Flag("경영학부", "Department of Business Administration"), Flag("교육문화연계전공", "Education-Culture Linkage Program")]
    t = FakeTranslator(fn=lambda s: "Professors from the Department of Korean Language and Literature, the Department of Business Administration and the "
                                    "Education-Culture Linkage Program attended.", flags=flags)
    d = make_pipeline(env, t, FakeProof(flags=flags))[0].run(art)
    assert [(i.term_ko, i.reason) for i in d.confirm_items] == [("교육문화연계전공", "not_in_glossary")]


def test_prompt_flags_unknown_names_by_uncertainty_not_by_who_owns_them():
    from translation.prompts import TRANSLATE_SYSTEM
    # 서강대 조직은 용어표에 없으면 항상, 외부 기관은 공식 영문명이 불확실할 때만 보고하게 한다
    assert "ONLY IF" in TRANSLATE_SYSTEM and "not confident" in TRANSLATE_SYSTEM
    assert "always flag" in TRANSLATE_SYSTEM and "job titles or roles" in TRANSLATE_SYSTEM
    assert "one English rendering for the same name" in TRANSLATE_SYSTEM


def test_anaphoric_phrases_are_not_names_to_confirm(env):
    # '동 대학원'(= 앞서 말한 서울대 대학원)은 조직 이름이 아니라 지시 표현이다
    art = article_html("<p>서울대학교를 졸업하고 동 대학원에서 학위를 받았다.</p>")
    flags = [Flag("동 대학원", "the same graduate school")]
    p, _ = make_pipeline(env, FakeTranslator(fn=lambda s: "He graduated from Seoul National University and earned a degree at "
                                                          "the same graduate school.", flags=flags), FakeProof(flags=flags))
    assert p.run(art).confirm_items == []


def test_prompt_keeps_title_faithful_and_explains_alumni_notation():
    from translation.prompts import PROOFREAD_SYSTEM, TRANSLATE_SYSTEM
    for prompt in (TRANSLATE_SYSTEM, PROOFREAD_SYSTEM):
        assert "translate the Korean `title` field only" in prompt
        assert "31st MBA cohort" in prompt and "NOT a year" in prompt
    assert "11. In `changes`" in PROOFREAD_SYSTEM  # 규칙 번호가 겹치지 않는다


def test_generic_college_word_is_not_reported_as_a_changed_official_name(env):
    art = article_html("<p>본교는 대학 발전의 성과와 대학의 미래 비전을 공유했다.</p>")
    p, _ = make_pipeline(env, FakeTranslator(fn=lambda s: "The university shared the achievements of its development and its future vision."),
                         FakeProof(flags=[]))
    assert p.run(art).confirm_items == []  # '대학'은 Colleges로 번역해야 하는 명칭이 아니다


def test_summary_shows_marks_captions_and_confirm_items(env):
    from translation.summary import format_summary

    art = article_html('<p>본교 신설센터가 문을 열었다.</p><figure data-photo-id="p1"><img src="https://s/a.jpg">'
                       '<figcaption>개소식</figcaption></figure>')
    art.photos = [__import__("common.models", fromlist=["Photo"]).Photo(
        photo_id="p1", source_url="https://s/a.jpg", position=1, caption_ko="개소식", link="https://give.sogang.ac.kr/")]
    flags = [Flag("신설센터", "New Unit")]
    p, _ = make_pipeline(env, FakeTranslator(fn=lambda s: "The New Unit opened." if "신설" in s.html else "Opening ceremony",
                                             flags=flags), FakeProof(flags=flags))
    text = format_summary(p.run(art), ["경고 하나"], ["s1: 수정"])
    for expected in ("[[c1: New Unit]]", "p1: 개소식 → ", "[링크 https://give.sogang.ac.kr/]", "c1 신설센터 (not_in_glossary)",
                     "[수집 경고 1건]", "[교정·검사 메모 1건]", "[영문 본문 1문단]"):
        assert expected in text, expected


def test_degrees_and_job_titles_are_not_names_to_confirm(env):
    # '석박통합과정'(학위 과정), '총동문회장'(직책)은 이름이 아니다. '총동문회'(단체)는 확인 대상으로 남는다
    art = article_html("<p>석박통합과정 학생과 총동문회장, 총동문회가 참석했다.</p>")
    flags = [Flag("석박통합과정", "integrated master's-doctoral program"), Flag("총동문회장", "President of the Alumni Association"),
             Flag("총동문회", "Alumni Association")]
    t = FakeTranslator(fn=lambda s: "An integrated master's-doctoral program student, the President of the Alumni Association "
                                    "and the Alumni Association attended.", flags=flags)
    d = make_pipeline(env, t, FakeProof(flags=flags))[0].run(art)
    assert [i.term_ko for i in d.confirm_items] == ["총동문회"]


def test_confirm_items_carry_a_sentence_for_the_reviewer_not_just_a_code(env):
    art = article_html("<p>본교 신설센터가 문을 열었고 본교 대학원도 참여했다.</p>")
    flags = [Flag("신설센터", "New Unit")]
    d = make_pipeline(env, FakeTranslator(fn=lambda s: "The New Unit and the graduate school took part.", flags=flags),
                      FakeProof(flags=flags))[0].run(art)
    by = {i.reason: i.label for i in d.confirm_items}
    assert by["not_in_glossary"] == "공식 영문명이 확실하지 않음 — 확인 필요"
    assert by["ambiguous"] == "공식 영문명이 둘 이상 — 어느 것을 쓸지 확인 필요"
    assert all(i.label and "_" not in i.label for i in d.confirm_items)


def test_small_numbers_written_as_english_words_are_not_reported_missing():
    from translation.base import check_segments
    from translation.segments import Segment

    src = [Segment("s1", "제1저자: 권진용, ISO 3종 통합인증, 2배 향상, 11번째 회")]
    ok = {"s1": "first author: Kwon; three ISO integrated certifications; twice the improvement; the eleventh edition"}
    assert check_segments(src, ok) == ([], [])
    errors, notes = check_segments(src, {"s1": "authors Kwon; ISO certifications; improvement"})
    assert errors == [] and len(notes) == 4  # 진짜 누락은 계속 잡는다


def test_generic_room_words_are_not_names_to_confirm(env):
    art = article_html("<p>행사는 리셉션홀과 강당에서 열렸다.</p>")
    flags = [Flag("리셉션홀", "Reception Hall"), Flag("강당", "auditorium")]
    t = FakeTranslator(fn=lambda s: "The event was held in the reception hall and the auditorium.", flags=flags)
    assert make_pipeline(env, t, FakeProof(flags=flags))[0].run(art).confirm_items == []


def test_korean_returned_instead_of_english_is_rejected_and_retried():
    """교정 모델이 국문 원문을 그대로 돌려준 실제 사례(551810)를 막는다."""
    from translation.base import looks_untranslated
    assert looks_untranslated("‘96학번 입학 30주년 기념 홈커밍데이’ 행사 개최")
    assert not looks_untranslated("Kim Ji-hyun (김지현), Chair of the Department")  # 괄호 병기는 통과
    assert not looks_untranslated("The 2026 Sogang Humanities Night")

    answers = iter([
        {"title": "한국어 제목", "segments": [{"id": "s1", "text": "한국어 문단이 그대로 남았습니다."}], "flagged_terms": [], "changes": []},
        {"title": "English title", "segments": [{"id": "s1", "text": "An English paragraph."}], "flagged_terms": [], "changes": []},
    ])

    class B:
        model, label = "m", "X"
        def json(self, system, messages, schema, name):
            return next(answers)
    segs = [Segment("s1", "p", "한국어 문단이 있다.")] if False else SEGS[:1]
    res = Proofreader(B()).proofread("제목", "Title", [(segs[0], "An English paragraph.")], [], [])
    assert res.title == "English title" and res.segments["s1"] == "An English paragraph."
