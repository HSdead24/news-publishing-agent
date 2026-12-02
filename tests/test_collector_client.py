import json
from dataclasses import replace

import httpx
import pytest

from collector.client import CollectError, SogangClient
from common.config import get_settings


@pytest.fixture
def settings(tmp_path):
    return replace(get_settings(), data_dir=tmp_path, request_interval=0)


def make_client(handler, settings, **kw):
    return SogangClient(settings, transport=httpx.MockTransport(handler), sleep=lambda s: None, **kw)


def ok(data):
    return httpx.Response(200, json={"statusCode": 200, "responseMessage": "GET SUCCESS", "data": data})


def test_list_page_sends_one_board_id_and_project_user_agent(settings):
    seen = {}

    def handler(req):
        seen["url"] = req.url
        seen["ua"] = req.headers["user-agent"]
        return ok({"list": [], "hasNextPage": False})

    make_client(handler, settings).list_page(610, 2, 15)
    assert seen["url"].path == "/api/api/v1/mainKo/BbsData/boardList"
    q = seen["url"].params
    assert q.get_list("bbsConfigFk") == ["610"]
    assert q["pageNum"] == "2" and q["pageSize"] == "15"
    assert seen["ua"] == settings.http_user_agent
    assert "Mozilla" not in seen["ua"]


def test_http_200_html_error_page_is_a_failure(settings):
    c = make_client(lambda req: httpx.Response(200, text="<html>The page you have requested Is not available.</html>"),
                    settings)
    with pytest.raises(CollectError) as e:
        c.list_page(143, 1)
    assert e.value.kind == "bad_response" and "오류 화면" in str(e.value)


def test_status_code_field_not_200_is_a_failure(settings):
    c = make_client(lambda req: httpx.Response(200, json={"statusCode": 500, "responseMessage": "ERROR"}), settings)
    with pytest.raises(CollectError) as e:
        c.get_detail(1)
    assert e.value.kind == "bad_response"


def test_retries_server_errors_then_succeeds(settings):
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(503) if len(calls) < 3 else ok({"list": []})

    assert make_client(handler, settings).list_page(143, 1) == {"list": []}
    assert len(calls) == 3


def test_gives_up_after_max_attempts(settings):
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(500)

    with pytest.raises(CollectError) as e:
        make_client(handler, settings).get_detail(1)
    assert e.value.kind == "http" and len(calls) == 3


def test_network_error_is_reported_after_retries(settings):
    def handler(req):
        raise httpx.ConnectError("boom")

    with pytest.raises(CollectError) as e:
        make_client(handler, settings).get_detail(1)
    assert e.value.kind == "network"


def test_403_is_not_retried(settings):
    calls = []

    def handler(req):
        calls.append(1)
        return httpx.Response(403)

    with pytest.raises(CollectError) as e:
        make_client(handler, settings).get_detail(1)
    assert e.value.kind == "blocked" and len(calls) == 1
    assert "HTTP_USER_AGENT" in str(e.value)


@pytest.mark.parametrize("data", [None, {"pkId": 1, "del": "Y"}])
def test_deleted_or_missing_article_is_not_found(settings, data):
    with pytest.raises(CollectError) as e:
        make_client(lambda req: ok(data), settings).get_detail(1)
    assert e.value.kind == "not_found"


def test_download_requires_image_content_type_and_sogang_host(settings):
    c = make_client(lambda req: httpx.Response(200, content=b"<html>", headers={"content-type": "text/html"}),
                    settings)
    with pytest.raises(CollectError) as e:
        c.download("https://www.sogang.ac.kr/dataview/board/143/x.jpg")
    assert e.value.kind == "bad_response"
    with pytest.raises(CollectError):
        c.download("https://example.com/x.jpg")
    c2 = make_client(lambda req: httpx.Response(200, content=b"\x89PNG", headers={"content-type": "image/png"}),
                     settings)
    assert c2.download("https://www.sogang.ac.kr/a.png") == (b"\x89PNG", "image/png")


def test_ssl_context_trusts_bundled_intermediate_and_still_verifies():
    import ssl

    from collector.client import make_ssl_context

    ctx = make_ssl_context()
    assert ctx.verify_mode == ssl.CERT_REQUIRED and ctx.check_hostname  # 검증을 끄지 않는다
    names = [dict(x[0] for x in c["subject"]).get("commonName") for c in ctx.get_ca_certs()]
    assert "Sectigo Public Server Authentication CA OV R36" in names
