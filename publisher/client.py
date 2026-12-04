"""WordPress REST API 호출.

- 인증: 애플리케이션 비밀번호(기본 인증). 주소: {WP_BASE_URL}/wp-json/wp/v2/
- 글·사진을 만드는 요청(POST)은 자동으로 다시 보내지 않는다. 응답을 못 받았을 때 서버에는 이미 만들어졌을 수
  있어서, 다시 보내면 같은 글이 두 번 생길 수 있기 때문이다. 대신 PublishError.ambiguous로 알리고
  호출한 쪽(service)이 슬러그로 글이 있는지 조회해 복구한다.
"""
import httpx

from common.config import Settings, get_settings, require, where
from common.logging import get_logger

log = get_logger("publisher.client")

# 요청이 서버에 도달하지 못했음이 확실한 예외 (이때는 안전하게 다시 보낼 수 있다)
_NOT_SENT = (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout)


class PublishError(RuntimeError):
    """게시 실패. message는 담당자에게 보여 줄 수 있는 설명이다.

    kind: auth | permission | network | not_found | wp_error | bad_response | not_approved | file
    ambiguous: 요청을 보냈지만 결과를 모르는 경우(응답 유실 등)
    """

    def __init__(self, kind: str, message: str, ambiguous: bool = False, status: int | None = None):
        super().__init__(message)
        self.kind, self.ambiguous, self.status = kind, ambiguous, status


class WordPressClient:
    def __init__(self, base_url: str, user: str, app_password: str, timeout: float = 30.0,
                 transport: httpx.BaseTransport | None = None):
        self.base_url = base_url.rstrip("/")
        self._http = httpx.Client(
            base_url=self.base_url + "/wp-json/wp/v2/", auth=(user, app_password), timeout=timeout,
            transport=transport, headers={"Accept": "application/json", "User-Agent": "SogangNewsAgent/0.1"})

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> "WordPressClient":
        s = require("WP_BASE_URL", "WP_USER", "WP_APP_PASSWORD", settings=settings or get_settings())
        return cls(s.wp_base_url, s.wp_user, s.wp_app_password, timeout=max(s.request_timeout, 60.0))

    def close(self) -> None:
        self._http.close()

    # --- 공통 --------------------------------------------------
    def _request(self, method: str, path: str, **kw):
        try:
            r = self._http.request(method, path, **kw)
        except _NOT_SENT as e:
            raise PublishError("network", f"WordPress에 연결하지 못했습니다. 주소({self.base_url})와 WordPress 실행 상태를 "
                                          f"확인하세요. ({type(e).__name__})") from e
        except httpx.TransportError as e:
            # 보냈는지 모르는 경우: 쓰기 요청이면 결과가 불확실하다
            raise PublishError("network", f"WordPress의 응답을 받지 못했습니다. WordPress가 실행 중인지 확인하세요. ({type(e).__name__})",
                               ambiguous=method.upper() != "GET") from e
        if r.status_code in (401,):
            raise PublishError("auth", "WordPress 로그인 정보가 올바르지 않습니다. " + where(
                ".env의 WP_USER, WP_APP_PASSWORD를 확인하세요.", "메뉴의 설정에서 게시용 계정과 애플리케이션 비밀번호를 확인하세요."),
                               status=401)
        if r.status_code == 403:
            raise PublishError("permission", f"WordPress 계정에 이 작업의 권한이 없습니다. ({_wp_message(r)})", status=403)
        if r.status_code == 404 and "rest_no_route" in r.text:
            raise PublishError("not_found", "WordPress REST API 주소를 찾을 수 없습니다. WP_BASE_URL과 고유주소 설정을 확인하세요.",
                               status=404)
        if r.status_code == 413:
            raise PublishError("wp_error", "사진 또는 글의 크기가 WordPress 서버의 한도를 넘었습니다. (HTTP 413) 시험용 WordPress는 "
                                           "wordpress/uploads.ini의 upload_max_filesize·post_max_size를 늘린 뒤 다시 시작하세요.", status=413)
        if r.status_code >= 400:
            raise PublishError("wp_error", f"WordPress가 요청을 거부했습니다. (HTTP {r.status_code}) {_wp_message(r)}",
                               status=r.status_code)
        try:
            return r.json()
        except ValueError:
            raise PublishError("bad_response", "WordPress가 JSON이 아닌 응답을 돌려줬습니다. WP_BASE_URL이 맞는지 확인하세요.")

    # --- 연결 확인 ---------------------------------------------
    def check(self) -> dict:
        me = self._request("GET", "users/me", params={"context": "edit"})
        caps = me.get("capabilities", {})
        missing = [c for c in ("edit_posts", "publish_posts", "upload_files") if not caps.get(c)]
        if missing:
            raise PublishError("permission", f"WordPress 계정에 필요한 권한이 없습니다: {', '.join(missing)}")
        return {"name": me.get("name"), "roles": me.get("roles")}

    # --- 미디어 ------------------------------------------------
    def find_media(self, slug: str) -> dict | None:
        items = self._request("GET", "media", params={"slug": slug, "per_page": 1})
        return items[0] if items else None

    def get_media(self, media_id: int) -> dict | None:
        try:
            return self._request("GET", f"media/{media_id}")
        except PublishError as e:
            if e.status == 404:
                return None
            raise

    def upload_media(self, data: bytes, filename: str, mime: str, alt_text: str = "", caption: str = "") -> dict:
        m = self._request("POST", "media", content=data, headers={
            "Content-Disposition": f'attachment; filename="{filename}"', "Content-Type": mime})
        patch = {"alt_text": alt_text, "caption": caption}
        try:
            m = self._request("POST", f"media/{m['id']}", json=patch) or m
        except PublishError as e:  # 사진은 올라갔으니 메타 정보 실패로 전체를 실패시키지 않는다
            log.warning("미디어 %s 설명 저장 실패: %s", m.get("id"), e)
        return m

    # --- 카테고리 ----------------------------------------------
    def category_id(self, slug: str, name: str) -> int:
        items = self._request("GET", "categories", params={"slug": slug})
        if items:
            return items[0]["id"]
        return self._request("POST", "categories", json={"name": name, "slug": slug})["id"]

    # --- 글 ----------------------------------------------------
    def find_post(self, slug: str) -> dict | None:
        items = self._request("GET", "posts", params={"slug": slug, "status": "any", "context": "edit", "per_page": 1})
        return items[0] if items else None

    def get_post(self, post_id: int) -> dict | None:
        try:
            return self._request("GET", f"posts/{post_id}", params={"context": "edit"})
        except PublishError as e:
            if e.status == 404:
                return None
            raise

    def list_posts(self, post_ids: list[int], timeout: float = 8.0) -> list[dict]:
        """여러 글의 상태를 한 번에 조회한다(최대 100개). 휴지통·비공개 글도 포함하고, 영구 삭제된 글은 빠진다."""
        items = self._request("GET", "posts", timeout=timeout, params={
            "include": ",".join(map(str, post_ids)), "status": "publish,future,draft,pending,private,trash",
            "context": "edit", "per_page": 100, "_fields": "id,slug,status"})
        if not isinstance(items, list):
            raise PublishError("bad_response", "WordPress의 글 목록 응답을 읽지 못했습니다.")
        return items

    def create_post(self, payload: dict) -> dict:
        return self._request("POST", "posts", json=payload)

    def update_post(self, post_id: int, payload: dict) -> dict:
        return self._request("POST", f"posts/{post_id}", json=payload)


def _wp_message(r: httpx.Response) -> str:
    try:
        j = r.json()
        return f"{j.get('code', '')}: {j.get('message', '')}".strip(": ")
    except ValueError:
        return r.text[:200]
