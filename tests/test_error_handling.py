"""오류 대응 점검에서 찾은 약점들에 대한 테스트: 동시 게시, 오래된 버전, 큰 사진, 용어표 파일 문제, 잘못된 설정, 업로드 크기."""
import threading
import time
from dataclasses import replace

import httpx
import pytest
from fastapi.testclient import TestClient

from api.main import create_app
from common.config import ConfigError, get_settings
from common.models import PublishStatus
from glossary.build import GlossaryError
from glossary.matcher import Glossary
from publisher.client import PublishError, WordPressClient
from publisher.service import Publisher
from tests.test_api import Live, wait_job
from tests.test_publisher import env, make_article  # noqa: F401  (env는 pytest fixture)


# ═══ 게시 ═════════════════════════════════════════════════════════════
def test_double_click_publish_does_not_create_two_posts(env):
    settings, wp, client, store, tmp = env
    store.upsert_article("551968", "u", "people", "2026-12-01", "제목")
    wp.slow_lookup = 0.15  # 글 조회가 느려 두 요청이 겹치는 상황
    art = make_article(tmp)
    results = []

    def go():
        # API는 요청마다 Publisher를 새로 만든다 → 서로 다른 객체여도 같은 기사는 한 번에 하나만 처리해야 한다
        results.append(Publisher(client, store, settings).publish(art))

    threads = [threading.Thread(target=go) for _ in range(2)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert len(wp.posts) == 1, "같은 기사가 두 번 만들어졌다"
    assert [r.status for r in results] == [PublishStatus.SUCCESS] * 2
    assert results[0].post_id == results[1].post_id


def test_publishing_an_older_version_after_a_newer_one_is_refused(env):
    settings, wp, client, store, tmp = env
    store.upsert_article("551968", "u", "people", "2026-12-01", "제목")
    pub = Publisher(client, store, settings)
    pub.publish(make_article(tmp, version=1))
    pub.publish(make_article(tmp, version=2, title="Newer title"))
    r = pub.publish(make_article(tmp, version=1))
    assert r.status is PublishStatus.FAILED and r.failed_stage == "validate"
    assert "v2" in r.error and "최신" in r.error
    assert wp.posts[0]["title"]["raw"] == "Newer title"  # 최신 내용이 그대로 남아 있다


def test_too_large_upload_gets_an_actionable_message():
    def handler(req):
        return httpx.Response(413, text="Request Entity Too Large")

    c = WordPressClient("http://wp.test", "u", "p", transport=httpx.MockTransport(handler))
    with pytest.raises(PublishError) as e:
        c.upload_media(b"x", "a.jpg", "image/jpeg")
    assert "한도" in str(e.value) and "uploads.ini" in str(e.value) and "413" in str(e.value)


# ═══ 용어표 ═══════════════════════════════════════════════════════════
def test_missing_or_corrupt_glossary_file_gives_a_clear_message(tmp_path):
    with pytest.raises(GlossaryError, match="glossary.build|용어표 갱신"):
        Glossary(tmp_path / "none.json").find("발전홍보팀")
    bad = tmp_path / "bad.json"
    bad.write_text("{깨진", encoding="utf-8")
    with pytest.raises(GlossaryError, match="손상"):
        Glossary(bad).find("발전홍보팀")
    wrong = tmp_path / "wrong.json"
    wrong.write_text('{"entries": [{"en": "x"}]}', encoding="utf-8")  # ko가 없는 항목
    with pytest.raises(GlossaryError, match="손상"):
        Glossary(wrong).find("발전홍보팀")


# ═══ 설정 ═════════════════════════════════════════════════════════════
@pytest.mark.parametrize("name,value", [("REQUEST_TIMEOUT", "abc"), ("WATCH_INTERVAL_SEC", "열 분"),
                                        ("REQUEST_INTERVAL", "x"), ("SAMPLE_STEP_SECONDS", "")])
def test_non_numeric_settings_explain_which_value_is_wrong(monkeypatch, name, value):
    monkeypatch.setenv(name, value)
    if value == "":
        get_settings()  # 빈 값은 기본값을 쓴다
        return
    with pytest.raises(ConfigError, match=name):
        get_settings()


# ═══ API ═════════════════════════════════════════════════════════════
@pytest.fixture
def live(tmp_path):
    l = Live(tmp_path)
    with TestClient(create_app(services=l.svc)) as c:
        l.client = c
        yield l


def test_oversized_glossary_upload_is_refused(live):
    r = live.client.post("/glossary/preview", files={"file": ("big.xlsx", b"0" * (10 * 1024 * 1024 + 1))})
    assert r.status_code == 422 and r.json()["error"]["kind"] == "glossary" and "10MB" in r.json()["error"]["message"]


def test_translate_job_reports_missing_glossary_as_a_failure_with_instructions(live):
    live.site.add(551959, "20261201111619", 143)
    (live.tmp / "glossary" / "glossary.json").unlink()
    job = wait_job(live.client, live.client.post("/articles/551959/translate").json()["job_id"])
    assert job["status"] == "failed" and job["error"]["kind"] == "glossary"
    assert "용어표" in job["error"]["message"]


def test_health_stays_up_when_the_glossary_is_missing(live):
    (live.tmp / "glossary" / "glossary.json").unlink()
    r = live.client.get("/health")
    assert r.status_code == 200 and r.json()["glossary"]["entries"] == 0


# ═══ 게시 보안: 허용되지 않은 파일·위험한 HTML ═══════════════════════════
def test_photo_paths_outside_the_data_folder_are_refused(env):
    from pathlib import Path

    from common.models import ApprovedArticle, Photo

    settings, wp, client, store, tmp = env
    secret = Path(__file__)  # data 폴더 밖의 아무 파일 (실제로는 .env 같은 비밀 파일일 수 있다)
    art = ApprovedArticle(article_id="551968", version=1, title="T", body='<figure data-photo-id="p1"><img src="x"></figure>',
                          photos=[Photo(photo_id="p1", source_url="https://s/p1.jpg", local_path=str(secret), position=1)])
    r = Publisher(client, store, settings).publish(art)
    assert r.status is PublishStatus.FAILED and r.failed_stage == "media_upload" and "허용" in r.error
    assert wp.media == [] and wp.posts == []


def test_non_image_files_are_refused_even_inside_the_data_folder(env):
    from common.models import ApprovedArticle, Photo

    settings, wp, client, store, tmp = env
    f = tmp / "notes.txt"
    f.write_text("비밀", encoding="utf-8")
    art = ApprovedArticle(article_id="551968", version=1, title="T", body='<figure data-photo-id="p1"><img src="x"></figure>',
                          photos=[Photo(photo_id="p1", source_url="https://s/p1.jpg", local_path=str(f), position=1)])
    r = Publisher(client, store, settings).publish(art)
    assert r.status is PublishStatus.FAILED and "이미지" in r.error and wp.media == []


def test_dangerous_html_is_removed_before_publishing(env):
    from common.models import ApprovedArticle

    settings, wp, client, store, tmp = env
    body = ('<p onclick="steal()">Hi</p><script>alert(1)</script><a href="javascript:evil()">link</a>'
            '<iframe src="https://evil.example.com/x"></iframe><iframe src="https://www.youtube.com/embed/abc"></iframe>'
            '<style>p{display:none}</style><p>Safe text</p>')
    r = Publisher(client, store, settings).publish(ApprovedArticle(article_id="551968", version=1, title="T", body=body))
    assert r.status is PublishStatus.SUCCESS
    c = wp.posts[0]["content"]["raw"]
    for bad in ("<script", "onclick", "javascript:", "evil.example.com", "<style"):
        assert bad not in c, bad
    assert "Safe text" in c and "youtube.com/embed/abc" in c and ">Hi</p>" in c and ">link</a>" in c  # 글은 남긴다


def test_linked_photo_keeps_its_link_in_wordpress_and_unsafe_links_are_dropped():
    from publisher.render import MediaRef, render_content

    fig = '<figure data-photo-id="p1" data-link="{}"><img src="x"></figure>'
    html = render_content("1", 1, fig.format("https://give.sogang.ac.kr/"), {"p1": MediaRef(7, "http://wp/u.jpg")})
    assert '<a href="https://give.sogang.ac.kr/"><img ' in html and 'src="http://wp/u.jpg"' in html  # 속성 순서는 상관없다
    assert '"linkDestination":"custom"' in html and html.index("<a ") < html.index("<img ") < html.index("</a>")
    html = render_content("1", 1, fig.format("javascript:evil()"), {"p1": MediaRef(7, "http://wp/u.jpg")})
    assert "javascript" not in html and "<a " not in html and '"linkDestination":"none"' in html
