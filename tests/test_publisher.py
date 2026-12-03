import json
import re
import time
from dataclasses import replace

import httpx
import pytest

from common.config import get_settings
from common.models import ApprovedArticle, Photo, PublishStatus
from common.store import Store
from publisher.client import PublishError, WordPressClient
from publisher.render import parse_marker, render_content, MediaRef
from publisher.service import Publisher, post_slug

BASE = "http://wp.test"


class FakeWP:
    """가짜 WordPress REST API."""

    def __init__(self):
        self.posts, self.media, self.cats = [], [], {}
        self.next_id = 100
        self.log = []                  # (method, path)
        self.auth_fail = False
        self.upload_fail_at = None     # n번째 사진 업로드를 실패시킨다(1부터)
        self.create_mode = "ok"        # ok | http500 | lost_after_create | lost_before_create
        self.lookup_fail = False       # 글 조회(GET posts?slug=)를 실패시킨다
        self.slow_lookup = 0.0         # 글 조회를 이만큼(초) 늦춘다 (동시 요청이 겹치는 상황 시험)

    def _id(self):
        self.next_id += 1
        return self.next_id

    def count(self, method, path):
        return sum(1 for m, p in self.log if m == method and p == path)

    def __call__(self, req: httpx.Request) -> httpx.Response:
        path = req.url.path.split("/wp-json/wp/v2/", 1)[1]
        self.log.append((req.method, path))
        q = dict(req.url.params)
        body = json.loads(req.content) if req.content and "json" in req.headers.get("content-type", "") else None
        if self.auth_fail:
            return httpx.Response(401, json={"code": "rest_not_logged_in", "message": "no"})
        if path == "users/me":
            return httpx.Response(200, json={"name": "news-agent", "roles": ["editor"],
                                             "capabilities": {"edit_posts": True, "publish_posts": True,
                                                              "upload_files": True}})
        if path == "media" and req.method == "GET":
            return httpx.Response(200, json=[m for m in self.media if m["slug"] == q.get("slug")])
        if re.fullmatch(r"media/\d+", path) and req.method == "GET":
            m = next((m for m in self.media if m["id"] == int(path.split("/")[1])), None)
            return httpx.Response(200, json=m) if m else httpx.Response(404, json={"code": "rest_post_invalid_id"})
        if path == "media" and req.method == "POST":
            if self.upload_fail_at and len([1 for m, p in self.log if (m, p) == ("POST", "media")]) == self.upload_fail_at:
                return httpx.Response(500, json={"code": "upload_error", "message": "disk full"})
            fn = re.search(r'filename="([^"]+)"', req.headers["content-disposition"]).group(1)
            m = {"id": self._id(), "slug": fn.rsplit(".", 1)[0], "source_url": f"{BASE}/wp-content/uploads/{fn}"}
            self.media.append(m)
            return httpx.Response(201, json=m)
        if re.fullmatch(r"media/\d+", path) and req.method == "POST":
            return httpx.Response(200, json=next(m for m in self.media if m["id"] == int(path.split("/")[1])))
        if path == "categories" and req.method == "GET":
            return httpx.Response(200, json=[{"id": self.cats[q["slug"]]}] if q["slug"] in self.cats else [])
        if path == "categories" and req.method == "POST":
            self.cats[body["slug"]] = self._id()
            return httpx.Response(201, json={"id": self.cats[body["slug"]]})
        if path == "posts" and req.method == "GET" and "include" in q:   # 여러 글의 상태를 한 번에 조회
            if self.lookup_fail:
                return httpx.Response(500, json={"code": "x", "message": "db down"})
            ids, wanted = {int(i) for i in q["include"].split(",")}, q["status"].split(",")
            return httpx.Response(200, json=[{"id": p["id"], "slug": p["slug"], "status": p["status"]}
                                             for p in self.posts if p["id"] in ids and p["status"] in wanted])
        if path == "posts" and req.method == "GET":
            if self.lookup_fail:
                return httpx.Response(500, json={"code": "x", "message": "db down"})
            found = [p for p in self.posts if p["slug"] == q.get("slug") and p["status"] != "trash"]  # 먼저 조회하고
            if self.slow_lookup:
                time.sleep(self.slow_lookup)  # 응답이 늦게 도착한다 → 그 사이 다른 요청이 글을 만들 수 있다(경합)
            return httpx.Response(200, json=found)
        if re.fullmatch(r"posts/\d+", path) and req.method == "GET":
            p = next((p for p in self.posts if p["id"] == int(path.split("/")[1])), None)
            return httpx.Response(200, json=p) if p else httpx.Response(404, json={"code": "rest_post_invalid_id"})
        if path == "posts" and req.method == "POST":
            if self.create_mode == "http500":
                return httpx.Response(500, json={"code": "internal", "message": "boom"})
            if self.create_mode == "lost_before_create":
                raise httpx.ReadTimeout("no response")
            post = {"id": self._id(), "slug": body["slug"], "status": body["status"],
                    "link": f"{BASE}/{body['slug']}/", "title": {"raw": body["title"]},
                    "content": {"raw": body["content"]}, "categories": body["categories"],
                    "featured_media": body.get("featured_media")}
            self.posts.append(post)
            if self.create_mode == "lost_after_create":
                raise httpx.ReadTimeout("response lost")
            return httpx.Response(201, json=post)
        if re.fullmatch(r"posts/\d+", path) and req.method == "POST":
            p = next(p for p in self.posts if p["id"] == int(path.split("/")[1]))
            p.update({"title": {"raw": body["title"]}, "content": {"raw": body["content"]}, "status": body["status"],
                      "slug": body["slug"]})
            return httpx.Response(200, json=p)
        return httpx.Response(404, json={"code": "rest_no_route", "message": "no route"})


@pytest.fixture
def env(tmp_path):
    settings = replace(get_settings(), data_dir=tmp_path)
    wp = FakeWP()
    client = WordPressClient(BASE, "u", "p", transport=httpx.MockTransport(wp))
    store = Store(tmp_path / "t.db")
    return settings, wp, client, store, tmp_path


def make_article(tmp_path, version=1, n_photos=2, title="Professor Lim Elected", marks=False, missing_file=False):
    photos, figs = [], []
    for i in range(1, n_photos + 1):
        f = tmp_path / f"p{i}.jpg"
        f.write_bytes(b"\xff\xd8photo" + bytes([i]) * 50)
        photos.append(Photo(photo_id=f"p{i}", source_url=f"https://s/p{i}.jpg",
                            local_path=str(tmp_path / ("nope.jpg" if missing_file and i == 1 else f"p{i}.jpg")),
                            position=i, caption_en=f"Caption {i}"))
        figs.append(f'<figure data-photo-id="p{i}"><img src="https://s/p{i}.jpg"><figcaption>Caption {i}</figcaption></figure>')
    body = "<p><strong>Heading</strong></p>" + figs[0] + "<p>First paragraph v%d.</p>" % version + "".join(figs[1:])
    if marks:
        body += '<p><mark data-confirm-id="c1">New Unit</mark></p>'
    return ApprovedArticle(article_id="551968", version=version, title=title, body=body, photos=photos)


def publisher(env):
    settings, wp, client, store, _ = env
    store.upsert_article("551968", "u", "people", "2026-12-01", "제목")
    return Publisher(client, store, settings)


def test_success_uploads_photos_and_creates_one_post(env):
    settings, wp, client, store, tmp = env
    pub = publisher(env)
    art = make_article(tmp)
    r = pub.publish(art)
    assert r.status is PublishStatus.SUCCESS and r.post_url == f"{BASE}/sogang-551968/" and len(r.media_ids) == 2
    post = wp.posts[0]
    assert post["slug"] == "sogang-551968" and post["status"] == "publish"
    assert post["categories"] == [wp.cats["people"]]
    assert post["featured_media"] == r.media_ids[0]
    c = post["content"]["raw"]
    assert f"{BASE}/wp-content/uploads/sogang-551968-p1.jpg" in c and "https://s/p1.jpg" not in c
    assert 'class="wp-element-caption">▲ Caption 2</figcaption>' in c and "<!-- wp:image" in c
    assert parse_marker(c) == ("551968", 1)
    assert pub.verify(art, r) == []
    assert store.get_article("551968")["status"] == "published"
    assert store.last_publish("551968", 1)["status"] == "success"


def test_republishing_same_version_does_not_duplicate(env):
    settings, wp, client, store, tmp = env
    pub = publisher(env)
    art = make_article(tmp)
    r1 = pub.publish(art)
    posts_before, media_before = wp.count("POST", "posts"), wp.count("POST", "media")
    r2 = pub.publish(art)
    assert r2 == r1 and len(wp.posts) == 1
    assert wp.count("POST", "posts") == posts_before and wp.count("POST", "media") == media_before


def test_edited_version_updates_same_post_and_reuses_photos(env):
    settings, wp, client, store, tmp = env
    pub = publisher(env)
    pub.publish(make_article(tmp, version=1))
    uploads = wp.count("POST", "media")
    r = pub.publish(make_article(tmp, version=2, title="Professor Lim Elected (Updated)"))
    assert r.status is PublishStatus.SUCCESS and len(wp.posts) == 1
    assert wp.posts[0]["title"]["raw"] == "Professor Lim Elected (Updated)"
    assert parse_marker(wp.posts[0]["content"]["raw"]) == ("551968", 2)
    assert wp.count("POST", "media") == uploads  # 사진은 다시 올리지 않았다


def test_post_failure_keeps_uploaded_photos_and_retry_reuses_them(env):
    settings, wp, client, store, tmp = env
    pub = publisher(env)
    art = make_article(tmp)
    wp.create_mode = "http500"
    r = pub.publish(art)
    assert r.status is PublishStatus.FAILED and r.failed_stage == "create_post" and len(r.media_ids) == 2
    assert "HTTP 500" in r.error and wp.posts == []
    assert store.get_article("551968")["status"] == "publish_failed"
    uploads = wp.count("POST", "media")
    wp.create_mode = "ok"
    r2 = pub.publish(art)
    assert r2.status is PublishStatus.SUCCESS and r2.media_ids == r.media_ids
    assert wp.count("POST", "media") == uploads and len(wp.posts) == 1


def test_lost_response_after_create_is_recovered_without_duplicate(env):
    settings, wp, client, store, tmp = env
    pub = publisher(env)
    wp.create_mode = "lost_after_create"
    r = pub.publish(make_article(tmp))
    assert r.status is PublishStatus.SUCCESS and len(wp.posts) == 1 and r.post_id == wp.posts[0]["id"]


def test_lost_response_when_post_not_created_is_failed_and_retryable(env):
    settings, wp, client, store, tmp = env
    pub = publisher(env)
    wp.create_mode = "lost_before_create"
    r = pub.publish(make_article(tmp))
    assert r.status is PublishStatus.FAILED and "재시도할 수 있습니다" in r.error and wp.posts == []
    wp.create_mode = "ok"
    assert pub.publish(make_article(tmp)).status is PublishStatus.SUCCESS
    assert len(wp.posts) == 1


def test_lost_response_and_lookup_failure_is_unknown(env):
    settings, wp, client, store, tmp = env
    pub = publisher(env)
    wp.create_mode = "lost_after_create"
    orig = wp.__call__

    def flaky(req):
        # 글 만들기 요청 뒤에 오는 슬러그 조회는 실패시킨다 (첫 번째 조회는 게시 전 확인용이라 통과)
        if req.method == "GET" and req.url.path.endswith("/posts") and wp.count("POST", "posts") >= 1:
            wp.log.append((req.method, "posts"))
            return httpx.Response(500, json={"code": "x", "message": "db down"})
        return orig(req)

    pub.client = WordPressClient(BASE, "u", "p", transport=httpx.MockTransport(flaky))
    r = pub.publish(make_article(tmp))
    assert r.status is PublishStatus.UNKNOWN and r.media_ids and r.failed_stage == "create_post"


def test_auth_failure_stops_before_uploading(env):
    settings, wp, client, store, tmp = env
    pub = publisher(env)
    wp.auth_fail = True
    r = pub.publish(make_article(tmp))
    assert r.status is PublishStatus.FAILED and r.failed_stage == "connect" and "WP_APP_PASSWORD" in r.error
    assert wp.count("POST", "media") == 0


def test_photo_upload_failure_reports_partial_and_resumes(env):
    settings, wp, client, store, tmp = env
    pub = publisher(env)
    art = make_article(tmp, n_photos=3)
    wp.upload_fail_at = 2
    r = pub.publish(art)
    assert r.status is PublishStatus.FAILED and r.failed_stage == "media_upload" and len(r.media_ids) == 1
    assert wp.posts == []
    wp.upload_fail_at = None
    r2 = pub.publish(art)
    assert r2.status is PublishStatus.SUCCESS and len(r2.media_ids) == 3
    assert wp.count("POST", "media") == 3 + 1 - 1 + 1 - 1 or len(wp.media) == 3  # 첫 사진은 다시 올리지 않음
    assert len(wp.media) == 3


def test_unresolved_confirmation_marks_block_publishing(env):
    settings, wp, client, store, tmp = env
    pub = publisher(env)
    r = pub.publish(make_article(tmp, marks=True))
    assert r.status is PublishStatus.FAILED and r.failed_stage == "validate" and "확인이 필요한 표시" in r.error
    assert wp.count("POST", "media") == 0 and wp.posts == []
    r = pub.publish(make_article(tmp, title='<mark data-confirm-id="c1">New</mark> Title'))
    assert r.status is PublishStatus.FAILED and r.failed_stage == "validate"


def test_missing_photo_file_is_reported(env):
    settings, wp, client, store, tmp = env
    r = publisher(env).publish(make_article(tmp, missing_file=True))
    assert r.status is PublishStatus.FAILED and r.failed_stage == "media_upload" and "p1" in r.error


def test_photos_already_in_wordpress_are_reused_even_if_local_store_is_lost(env):
    settings, wp, client, store, tmp = env
    art = make_article(tmp)
    publisher(env).publish(art)
    uploads = wp.count("POST", "media")
    fresh = Publisher(client, Store(tmp / "other.db"), settings)  # 저장소를 잃은 상태
    wp.posts.clear()
    r = fresh.publish(art)
    assert r.status is PublishStatus.SUCCESS and wp.count("POST", "media") == uploads


def test_verify_reports_differences(env):
    settings, wp, client, store, tmp = env
    pub = publisher(env)
    art = make_article(tmp)
    r = pub.publish(art)
    wp.posts[0]["content"]["raw"] = wp.posts[0]["content"]["raw"].replace("First paragraph", "Changed paragraph")
    wp.posts[0]["title"]["raw"] = "Other title"
    diffs = pub.verify(art, r)
    assert "제목이 다릅니다." in diffs and "본문 문단이 다릅니다." in diffs


def test_render_marks_article_and_wraps_images():
    html = render_content("1", 3, '<p>a</p><figure data-photo-id="p1"><img src="x"><figcaption>c &amp; d</figcaption></figure>',
                          {"p1": MediaRef(7, "http://wp/u.jpg")})
    for attr in ('src="http://wp/u.jpg"', 'alt="c &amp; d"', 'class="wp-image-7"'):  # 속성 순서는 상관없다
        assert attr in html
    assert parse_marker(html) == ("1", 3)
    with pytest.raises(PublishError):
        render_content("1", 1, '<figure data-photo-id="p9"></figure>', {})


def test_caption_gets_one_arrow_mark():
    media = {"p1": MediaRef(7, "http://wp/u.jpg")}
    for caption in ("Opening", "▲ Opening"):
        out = render_content("1", 1, f'<figure data-photo-id="p1"><img src="x"><figcaption>{caption}</figcaption></figure>', media)
        assert ">▲ Opening</figcaption>" in out
    assert "▲" not in render_content("1", 1, '<figure data-photo-id="p1"><img src="x"></figure>', media)


def test_client_error_messages_are_readable():
    def t(status, body=None, exc=None):
        def h(req):
            if exc:
                raise exc
            return httpx.Response(status, json=body or {})
        return WordPressClient(BASE, "u", "p", transport=httpx.MockTransport(h))

    with pytest.raises(PublishError) as e:
        t(0, exc=httpx.ConnectError("refused")).check()
    assert e.value.kind == "network" and "WordPress" in str(e.value) and not e.value.ambiguous
    with pytest.raises(PublishError) as e:
        t(404, {"code": "rest_no_route"}).check()
    assert e.value.kind == "not_found" and "고유주소" in str(e.value)
    with pytest.raises(PublishError) as e:
        t(200, {"name": "x", "roles": [], "capabilities": {"edit_posts": True}}).check()
    assert e.value.kind == "permission" and "publish_posts" in str(e.value)
    with pytest.raises(PublishError) as e:
        t(0, exc=httpx.ReadTimeout("t")).create_post({})
    assert e.value.ambiguous  # 쓰기 요청의 응답 유실은 결과 불명
