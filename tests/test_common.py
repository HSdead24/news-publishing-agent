import logging

import pytest

from common.config import ConfigError, Settings, require
from common.logging import MaskSecrets
from common.models import ApprovedArticle, Board, Draft, PublishResult, PublishStatus
from common.store import Store


def _settings(**kw):
    base = dict(wp_base_url="http://x", wp_user="", wp_app_password="", data_dir=None,
                log_dir=None, request_timeout=30, watch_interval_sec=600)
    base.update(kw)
    return Settings(**base)


def test_require_reports_all_missing_with_hints():
    with pytest.raises(ConfigError) as e:
        require("TRANSLATE_API_KEY", "PROOFREAD_API_KEY", settings=_settings(proofread_api_key="ok"))
    assert "TRANSLATE_API_KEY" in str(e.value)
    assert "PROOFREAD_API_KEY" not in str(e.value)


def test_require_passes_when_filled():
    s = _settings(translate_api_key="a")
    assert require("TRANSLATE_API_KEY", settings=s) is s


def test_log_masks_secrets(monkeypatch):
    monkeypatch.setenv("TRANSLATE_API_KEY", "my-secret-value-123")
    rec = logging.LogRecord("t", logging.INFO, "", 0, "key=my-secret-value-123 sk-abcdefghij12345", (), None)
    MaskSecrets().filter(rec)
    assert "my-secret-value-123" not in rec.msg
    assert "sk-abcdefghij12345" not in rec.msg


@pytest.fixture
def store(tmp_path):
    return Store(tmp_path / "t.db")


def test_upsert_article_dedupes_by_article_id(store):
    assert store.upsert_article("100", "u", "news", "2026-12-01", "제목") is True
    store.set_status("100", "proofread")
    # 같은 기사를 다시 발견해도 새로 만들지 않고 기존 상태를 유지한다
    assert store.upsert_article("100", "u", "people", "2026-12-01", "제목") is False
    a = store.get_article("100")
    assert a["status"] == "proofread" and a["board"] == "news"
    assert len(store.list_articles()) == 1


def test_stage_results_resume_from_failed_stage(store):
    store.upsert_article("1", "u", "news", "2026-12-01", "t")
    store.save_stage("1", "translate", {"title_en": "T"})
    store.save_stage("1", "proofread", error="rate limit")
    assert store.get_stage("1", "translate") == {"title_en": "T"}
    assert store.get_stage("1", "proofread") is None  # 실패 → 이 단계부터 재시도
    store.save_stage("1", "proofread", {"title_en": "T2"})
    assert store.get_stage("1", "proofread") == {"title_en": "T2"}


def test_watch_baseline_is_set_once(store):
    first = store.init_watch("news")
    assert store.init_watch("news") == first
    store.mark_watch_success("news", "200")
    w = store.get_watch("news")
    assert w["last_article_id"] == "200" and w["last_success_at"]


def test_publish_log_returns_latest(store):
    store.log_publish("1", 1, "failed", {"error": "x"})
    store.log_publish("1", 1, "success", {"post_id": 5})
    assert store.last_publish("1", 1)["status"] == "success"
    assert store.last_publish("1", 2) is None


def test_models_roundtrip():
    d = Draft(article_id="1", title_ko="제목", body_ko="본문")
    assert d.title_en is None and d.photos == []
    r = PublishResult(article_id="1", version=1, status=PublishStatus.FAILED,
                      media_ids=[7], failed_stage="create_post", error="500")
    assert PublishResult.model_validate_json(r.model_dump_json()) == r
    assert Board("news") is Board.NEWS
    ApprovedArticle(article_id="1", version=1, title="T", body="B")


def test_evaluation_key_errors_tell_the_operator_to_replace_the_key(monkeypatch):
    from translation.base import EVALUATION_HINT, wrap_api_error

    class RateLimitError(Exception):
        pass

    class AuthenticationError(Exception):
        pass

    monkeypatch.setenv("EDITORIAL_DESKTOP", "1")
    monkeypatch.setenv("EDITORIAL_EVAL_KEYS", "OpenAI,Claude")
    for error in (RateLimitError("429"), AuthenticationError("401")):
        assert EVALUATION_HINT in str(wrap_api_error(error, "OpenAI"))
    # 본인 키(평가용이 아닌 서비스)는 평가용 안내 대신 설정에서 교체하라는 안내만
    own = str(wrap_api_error(RateLimitError("429"), "Gemini"))
    assert EVALUATION_HINT not in own and "설정에서 교체" in own
    # 개발 실행(.env)에서는 평가용 안내가 붙지 않는다
    monkeypatch.delenv("EDITORIAL_DESKTOP")
    assert EVALUATION_HINT not in str(wrap_api_error(RateLimitError("429"), "OpenAI"))


def test_missing_setting_messages_point_to_the_settings_screen_in_the_desktop_app(monkeypatch):
    from dataclasses import replace

    from common.config import ConfigError, get_settings, require
    s = replace(get_settings(), translate_api_key="")
    monkeypatch.delenv("EDITORIAL_DESKTOP", raising=False)
    with pytest.raises(ConfigError, match=r"\.env의 TRANSLATE_API_KEY"):
        require("TRANSLATE_API_KEY", settings=s)
    monkeypatch.setenv("EDITORIAL_DESKTOP", "1")
    with pytest.raises(ConfigError) as e:
        require("TRANSLATE_API_KEY", settings=s)
    assert "1차 번역 API 키" in str(e.value) and "설정" in str(e.value) and ".env" not in str(e.value)
