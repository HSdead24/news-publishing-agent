"""OpenAI 호환 서비스(Gemini 등)로 번역·교정하는 경로와 서비스 선택."""
import json
import re
from dataclasses import replace
from types import SimpleNamespace

import pytest

from common.config import ConfigError, get_settings
from translation.base import Flag, TranslateError, check_segments
from translation.factory import make_proofreader, make_translator
from translation.chat_backends import GEMINI_BASE_URL, OpenAICompatChat
from translation.proofread_step import Proofreader
from translation.translate_step import Translator
from translation.prompts import TRANSLATE_SYSTEM
from translation.segments import Segment

SEGS = [Segment("s1", "<strong>첫째</strong>"), Segment("s2", "둘째")]


class FakeCompat:
    """chat.completions.create만 흉내 내는 OpenAI 호환 클라이언트."""

    def __init__(self, *responders):
        self.responders, self.calls = list(responders), []
        self.chat = SimpleNamespace(completions=self)

    def create(self, **kw):
        self.calls.append(kw)
        out = self.responders[min(len(self.calls), len(self.responders)) - 1](kw)
        if isinstance(out, Exception):
            raise out
        msg = SimpleNamespace(content=json.dumps(out, ensure_ascii=False), refusal=None)
        return SimpleNamespace(choices=[SimpleNamespace(message=msg, finish_reason="stop")])


def good(kw):
    # 재시도·대체 모드에서는 마지막 메시지가 안내문이므로, 기사 본문이 든 메시지를 찾는다
    body = next(m["content"] for m in kw["messages"] if "<article>" in m["content"])
    payload = json.loads(re.search(r"<article>\n(.*)\n</article>", body, re.S).group(1))
    return {"title": "EN " + payload["title"],
            "segments": [{"id": s["id"], "text": "EN " + s["ko"]} for s in payload["segments"]], "flagged_terms": []}


def test_compat_translator_sends_system_prompt_and_strict_schema():
    fake = FakeCompat(good)
    res = Translator(OpenAICompatChat(fake, "gemini-2.5-flash", label="Gemini")).translate("제목", SEGS, ["발전홍보팀 → Office of Public Affairs"])
    call = fake.calls[0]
    assert call["model"] == "gemini-2.5-flash"
    assert call["messages"][0] == {"role": "system", "content": TRANSLATE_SYSTEM}
    assert call["response_format"]["type"] == "json_schema" and call["response_format"]["json_schema"]["strict"] is True
    assert "발전홍보팀 → Office of Public Affairs" in call["messages"][1]["content"]
    assert res.title == "EN 제목" and res.segments["s1"] == "EN <strong>첫째</strong>"


def test_translator_retries_with_feedback_on_any_backend():
    def first_bad(kw):
        d = good(kw)
        d["segments"] = d["segments"][:1]
        return d

    fake = FakeCompat(first_bad, good)
    res = Translator(OpenAICompatChat(fake, "m")).translate("제목", SEGS, [])
    assert len(fake.calls) == 2 and set(res.segments) == {"s1", "s2"}
    assert "s2" in fake.calls[1]["messages"][-1]["content"]


def test_falls_back_to_loose_json_mode_when_schema_is_not_supported():
    class BadRequestError(Exception):
        pass

    fake = FakeCompat(lambda kw: BadRequestError("response_format json_schema is not supported"), good)
    res = Translator(OpenAICompatChat(fake, "m", label="Gemini")).translate("제목", SEGS, [])
    assert [c["response_format"]["type"] for c in fake.calls] == ["json_schema", "json_object"]
    assert "JSON schema" in fake.calls[1]["messages"][-1]["content"] and res.title == "EN 제목"


def test_unrelated_bad_request_is_not_retried_and_is_reported_with_provider_name():
    class BadRequestError(Exception):
        pass

    fake = FakeCompat(lambda kw: BadRequestError("your credit balance is too low"))
    with pytest.raises(TranslateError) as e:
        Translator(OpenAICompatChat(fake, "m", label="Gemini")).translate("제목", SEGS, [])
    assert len(fake.calls) == 1 and e.value.kind == "bad_request" and "Gemini" in str(e.value)


def test_rate_limit_message_names_the_provider():
    class RateLimitError(Exception):
        pass

    fake = FakeCompat(lambda kw: RateLimitError("429 quota"))
    with pytest.raises(TranslateError) as e:
        OpenAICompatChat(fake, "m", label="Gemini").json("sys", [{"role": "user", "content": "x"}], {"type": "object"}, "n")
    assert e.value.kind == "rate_limit" and "Gemini" in str(e.value)


def test_json_mode_list_wrapper_is_unwrapped():
    fake = FakeCompat(lambda kw: [{"title": "t", "segments": [], "flagged_terms": []}])
    assert OpenAICompatChat(fake, "m", label="Gemini").json("sys", [], {}, "n")["title"] == "t"


def test_proofreader_can_use_the_same_compat_path():
    def respond(kw):
        p = json.loads(re.search(r"<article>\n(.*)\n</article>", kw["messages"][1]["content"], re.S).group(1))
        return {"title": p["title"]["en"], "segments": [{"id": s["id"], "text": s["en"] + "!"} for s in p["segments"]],
                "changes": [], "flagged_terms": [{"term_ko": "가", "tentative_en": "A"}]}

    fake = FakeCompat(respond)
    res = Proofreader(OpenAICompatChat(fake, "gemini-2.5-flash", label="Gemini")).proofread(
        "제목", "Title", [(SEGS[0], "<strong>First</strong>"), (SEGS[1], "Second")], [], [])
    assert res.segments["s2"] == "Second!" and res.flagged == [Flag("가", "A")]


# --- 서비스 선택 -----------------------------------------------------
ROLE_KEYS = dict(translate_api_key="", translate_model="", proofread_api_key="", proofread_model="")


def settings(**kw):
    return replace(get_settings(), **{**ROLE_KEYS, **kw})


def test_backend_table_matches_the_default_models():
    from common.config import DEFAULT_MODELS
    from translation.factory import BACKENDS
    assert set(BACKENDS) == set(DEFAULT_MODELS) == {"anthropic", "openai", "gemini"}


def test_default_providers_are_chatgpt_then_claude(monkeypatch):
    monkeypatch.setenv("TRANSLATE_PROVIDER", "")
    monkeypatch.setenv("PROOFREAD_PROVIDER", "")
    s = get_settings()
    assert (s.translate_provider, s.proofread_provider) == ("openai", "anthropic")


EXPECTED = {"anthropic": ("Claude", "claude-sonnet-5-5"), "openai": ("OpenAI", "gpt-6-luna"),
            "gemini": ("Gemini", "gemini-3.8-flash")}


@pytest.mark.parametrize("provider", ["anthropic", "openai", "gemini"])
def test_each_stage_accepts_every_provider_with_its_default_model(provider):
    label, model = EXPECTED[provider]
    s = settings(translate_provider=provider, translate_api_key="t-key", proofread_provider=provider, proofread_api_key="p-key")
    t, p = make_translator(s), make_proofreader(s)
    assert isinstance(t, Translator) and isinstance(p, Proofreader)
    assert (t.backend.label, t.model, t.backend.client.api_key) == (label, model, "t-key")
    assert (p.backend.label, p.model, p.backend.client.api_key) == (label, model, "p-key")


def test_openai_translation_with_claude_proofreading():
    s = settings(translate_provider="openai", translate_api_key="t-key", proofread_provider="anthropic", proofread_api_key="p-key")
    assert make_translator(s).backend.label == "OpenAI"
    assert make_proofreader(s).backend.label == "Claude"


def test_each_stage_uses_its_own_model_even_on_the_same_service():
    s = settings(translate_provider="gemini", translate_api_key="t", translate_model="gemini-3.8-flash",
                 proofread_provider="gemini", proofread_api_key="p", proofread_model=" gemini-3.5-flash-lite ")
    assert make_translator(s).model == "gemini-3.8-flash"
    assert make_proofreader(s).model == "gemini-3.5-flash-lite"
    assert str(make_translator(s).backend.client.base_url).rstrip("/") == GEMINI_BASE_URL.rstrip("/")


def test_missing_role_key_names_the_setting_to_fill():
    s = settings(translate_provider="openai", proofread_provider="anthropic")
    with pytest.raises(ConfigError, match="TRANSLATE_API_KEY"):
        make_translator(s)
    with pytest.raises(ConfigError, match="PROOFREAD_API_KEY"):
        make_proofreader(s)


def test_old_per_service_settings_are_no_longer_read(monkeypatch):
    for name, value in {"TRANSLATE_PROVIDER": "openai", "TRANSLATE_API_KEY": "", "TRANSLATE_MODEL": "",
                        "OPENAI_API_KEY": "old-key", "OPENAI_MODEL": "old-model"}.items():
        monkeypatch.setenv(name, value)
    with pytest.raises(ConfigError, match="TRANSLATE_API_KEY"):
        make_translator(get_settings())
    monkeypatch.setenv("TRANSLATE_API_KEY", "new-key")
    t = make_translator(get_settings())
    assert (t.backend.client.api_key, t.model) == ("new-key", "gpt-6-luna")


def test_unknown_provider_is_a_clear_error():
    with pytest.raises(TranslateError, match="TRANSLATE_PROVIDER는 anthropic, openai, gemini 중 하나"):
        make_translator(settings(translate_provider="foo"))
    with pytest.raises(TranslateError, match="PROOFREAD_PROVIDER는 anthropic, openai, gemini 중 하나"):
        make_proofreader(settings(proofread_provider="foo"))


# --- 이번 시험에서 찾은 개선 ------------------------------------------
def test_prompt_limits_official_names_to_sogangs_own_units():
    assert "refers to\n   Sogang University's own unit" in TRANSLATE_SYSTEM
    assert "다른" not in TRANSLATE_SYSTEM  # 프롬프트는 영어로 유지
    assert "law schools nationwide" in TRANSLATE_SYSTEM


def test_month_numbers_are_not_reported_as_missing():
    src = [Segment("s1", "11월 27일 열린 행사에 195명이 참여했고 임기는 2028년 12월 31일까지다.")]
    errors, notes = check_segments(src, {"s1": "On November 27, 195 people attended; the term ends December 31, 2028."})
    assert errors == [] and notes == []
    errors, notes = check_segments(src, {"s1": "On November 27, many people attended; the term ends December 31, 2028."})
    assert len(notes) == 1 and "195" in notes[0]  # 진짜 누락은 여전히 잡는다
