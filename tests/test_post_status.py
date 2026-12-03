"""게시한 글의 상태 확인과 다시 게시."""
import httpx
import pytest

from common.models import PublishStatus
from publisher.client import WordPressClient
from publisher.service import Publisher

from tests.test_publisher import BASE, env, make_article, publisher  # noqa: F401  (env는 fixture)


def trash(post):
    post.update(status="trash", slug=post["slug"] + "__trashed")  # WordPress는 휴지통 글의 슬러그를 바꾼다


def published(env):  # noqa: F811
    pub = publisher(env)
    art = make_article(env[4])
    return pub, art, pub.publish(art)


def check(pub, result):
    return pub.post_statuses({"551968": result.post_id})["551968"]


@pytest.mark.parametrize("change,expected", [
    (lambda wp: None, ("published", "publish")),
    (lambda wp: wp.posts.clear(), ("missing", None)),                                     # 영구 삭제
    (lambda wp: trash(wp.posts[0]), ("missing", "trash")),
    (lambda wp: wp.posts[0].update(status="private"), ("missing", "private")),
    (lambda wp: wp.posts[0].update(status="draft"), ("missing", "draft")),
    (lambda wp: wp.posts[0].update(slug="some-other-post"), ("missing", None)),           # 같은 번호의 다른 글
])
def test_post_status(env, change, expected):  # noqa: F811
    pub, _, result = published(env)
    change(env[1])
    status = check(pub, result)
    assert (status["state"], status["post_status"]) == expected


def test_status_is_unknown_when_wordpress_cannot_be_asked(env):  # noqa: F811
    _, wp, _, store, _ = env
    pub, _, result = published(env)
    wp.lookup_fail = True
    assert check(pub, result)["state"] == "unknown"
    wp.lookup_fail, wp.auth_fail = False, True
    assert check(pub, result)["state"] == "unknown"
    for error in (httpx.ConnectError("refused"), httpx.ReadTimeout("slow")):
        def broken(request, error=error):
            raise error
        client = WordPressClient(BASE, "u", "p", transport=httpx.MockTransport(broken))
        assert check(Publisher(client, store, env[0]), result)["state"] == "unknown"


def test_status_of_many_posts_uses_one_request_per_hundred(env):  # noqa: F811
    wp = env[1]
    pub = publisher(env)
    found = pub.post_statuses({str(i): i for i in range(1, 151)})
    assert len(found) == 150 and wp.count("GET", "posts") == 2


def test_republish_after_permanent_delete_makes_one_post_and_reuses_photos(env):  # noqa: F811
    wp = env[1]
    pub, art, _ = published(env)
    uploads = wp.count("POST", "media")
    wp.posts.clear()
    again = pub.publish(art)
    assert again.status is PublishStatus.SUCCESS and len(wp.posts) == 1
    assert wp.count("POST", "media") == uploads
    assert pub.publish(art) == again and len(wp.posts) == 1        # 두 번 눌러도 글은 하나


def test_republish_uploads_photos_again_when_they_were_deleted(env):  # noqa: F811
    wp = env[1]
    pub, art, _ = published(env)
    uploads = wp.count("POST", "media")
    wp.posts.clear()
    wp.media.clear()
    assert pub.publish(art).status is PublishStatus.SUCCESS
    assert wp.count("POST", "media") > uploads and len(wp.media) == 2


@pytest.mark.parametrize("hide", [trash, lambda p: p.update(status="private"), lambda p: p.update(status="draft")])
def test_republish_restores_the_same_post_instead_of_making_a_second_one(env, hide):  # noqa: F811
    wp = env[1]
    pub, art, first = published(env)
    hide(wp.posts[0])
    again = pub.publish(art)
    assert again.status is PublishStatus.SUCCESS and again.post_id == first.post_id
    assert len(wp.posts) == 1 and wp.posts[0]["status"] == "publish" and wp.posts[0]["slug"] == "sogang-551968"


def test_republish_does_not_overwrite_another_post_with_the_same_number(env):  # noqa: F811
    wp = env[1]
    pub, art, first = published(env)
    wp.posts[0].update(slug="other", content={"raw": "<p>another post</p>"})
    again = pub.publish(art)
    assert again.status is PublishStatus.SUCCESS and again.post_id != first.post_id
    assert wp.posts[0]["content"]["raw"] == "<p>another post</p>" and len(wp.posts) == 2
