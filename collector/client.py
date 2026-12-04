"""서강대 홈페이지 API 호출.

- 주소: https://www.sogang.ac.kr/api/api/v1/mainKo/ (api가 두 번 들어간다)
- 요청 사이 최소 간격을 두고, 일시적 오류는 재시도한다.
- HTTP 200이어도 JSON이 아니거나 statusCode가 200이 아니면 오류 화면으로 보고 실패 처리한다.
"""
import functools
import ssl
import time
from pathlib import Path
from urllib.parse import urlparse

import certifi
import httpx

from common.config import Settings, get_settings, where
from common.logging import get_logger

log = get_logger("collector.client")

BASE_URL = "https://www.sogang.ac.kr/api/api/v1/mainKo/"
REFERER = "https://www.sogang.ac.kr/ko/story/media-center"
ALLOWED_DOWNLOAD_HOSTS = ("sogang.ac.kr",)  # 사진은 서강대 도메인에서만 내려받는다


CERT_DIR = Path(__file__).parent / "certs"


@functools.lru_cache(maxsize=1)
def make_ssl_context() -> ssl.SSLContext:
    """HTTPS 인증서 검사용 설정.

    서강대 서버는 인증서 체인에서 중간 인증서를 빠뜨려(브라우저만 스스로 보완) Python이 검증에 실패한다.
    그래서 certifi의 공인 루트 목록에 collector/certs/*.pem(공개 중간 인증서)을 더한다. 검증을 끄지 않는다.
    """
    ctx = ssl.create_default_context(cafile=certifi.where())
    for pem in sorted(CERT_DIR.glob("*.pem")):
        ctx.load_verify_locations(cafile=str(pem))
    return ctx


class CollectError(RuntimeError):
    """수집 실패. kind로 원인을 구분하고 message는 담당자에게 보여 줄 수 있는 설명이다.

    kind: network | blocked | http | bad_response | not_found
    """

    def __init__(self, kind: str, message: str):
        super().__init__(message)
        self.kind = kind


class SogangClient:
    def __init__(self, settings: Settings | None = None, transport: httpx.BaseTransport | None = None,
                 sleep=time.sleep, max_attempts: int = 3, backoff: float = 1.0):
        self.settings = settings or get_settings()
        self._sleep = sleep
        self._max_attempts = max_attempts
        self._backoff = backoff
        self._last_request = 0.0
        self._http = httpx.Client(
            base_url=BASE_URL,
            timeout=self.settings.request_timeout,
            transport=transport,
            verify=make_ssl_context(),
            headers={
                "Accept": "application/json",
                "User-Agent": self.settings.http_user_agent,
                "Referer": REFERER,
            },
        )

    def close(self) -> None:
        self._http.close()

    # --- 공통 --------------------------------------------------
    def _throttle(self) -> None:
        wait = self.settings.request_interval - (time.monotonic() - self._last_request)
        if wait > 0:
            self._sleep(wait)
        self._last_request = time.monotonic()

    def _get(self, url: str, params=None, headers=None) -> httpx.Response:
        last: CollectError | None = None
        for attempt in range(1, self._max_attempts + 1):
            self._throttle()
            try:
                r = self._http.get(url, params=params, headers=headers)
            except httpx.TransportError as e:
                cause = e.__cause__ or e.__context__
                detail = f"{type(e).__name__}: {e}" + (f" ← {type(cause).__name__}: {cause}" if cause else "")
                last = CollectError(
                    "network", f"서강대 서버에 연결하지 못했습니다. 인터넷 연결, 프록시, 보안 프로그램(인증서 검사)을 "
                    f"확인하세요. [원인: {detail[:300]}]")
            else:
                code = r.status_code
                if code == 200:
                    return r
                if code == 403:
                    raise CollectError(
                        "blocked", "서강대 서버가 요청을 거부했습니다. (HTTP 403) "
                        + where("접속 환경을 확인하거나 .env의 HTTP_USER_AGENT를 확인하세요.", "인터넷 연결을 확인하고, 계속되면 운영 담당자에게 알려 주세요."))
                if code == 404:
                    raise CollectError("not_found", "요청한 데이터를 찾을 수 없습니다. (HTTP 404)")
                if code == 429 or code >= 500:
                    last = CollectError("http", f"서강대 서버가 일시적으로 응답하지 못했습니다. (HTTP {code})")
                else:
                    raise CollectError("http", f"서강대 서버 요청이 실패했습니다. (HTTP {code})")
            if attempt < self._max_attempts:
                delay = self._backoff * 2 ** (attempt - 1)
                log.warning("요청 재시도 %d/%d (%s): %s", attempt, self._max_attempts, last, url)
                self._sleep(delay)
        raise last  # type: ignore[misc]

    @staticmethod
    def _data(r: httpx.Response):
        try:
            body = r.json()
        except ValueError:
            raise CollectError(
                "bad_response", "서강대 서버가 데이터 대신 오류 화면을 돌려줬습니다. (HTTP 200이지만 JSON이 아님)")
        if not isinstance(body, dict) or body.get("statusCode") != 200:
            msg = body.get("responseMessage") if isinstance(body, dict) else None
            raise CollectError("bad_response", f"서강대 서버가 오류를 알렸습니다. ({msg or '알 수 없음'})")
        return body.get("data")

    # --- 목록·상세 ---------------------------------------------
    def list_page(self, config_id: int, page_num: int, page_size: int = 15) -> dict:
        """게시판 하나의 목록 한 페이지.

        `bbsConfigFk`를 여러 번 보내면 서버는 첫 번째 게시판만 돌려준다(실서버 확인, 2026-12-03).
        그래서 게시판마다 따로 조회하고 합친다.
        """
        params = [("pageNum", page_num), ("pageSize", page_size), ("category", ""), ("title", ""),
                  ("content", ""), ("username", ""), ("bbsConfigFk", config_id)]
        data = self._data(self._get("BbsData/boardList", params=params))
        if not isinstance(data, dict) or not isinstance(data.get("list"), list):
            raise CollectError("bad_response", "목록 응답 형식이 예상과 다릅니다.")
        return data

    def get_detail(self, pk_id: int | str) -> dict:
        data = self._data(self._get("BbsData", params={"pkId": pk_id}))
        if not isinstance(data, dict) or data.get("del") == "Y":
            raise CollectError("not_found", f"기사를 찾을 수 없거나 삭제되었습니다. (번호 {pk_id})")
        return data

    # --- 사진 --------------------------------------------------
    def download(self, url: str) -> tuple[bytes, str]:
        host = urlparse(url).hostname or ""
        if not any(host == h or host.endswith("." + h) for h in ALLOWED_DOWNLOAD_HOSTS):
            raise CollectError("bad_response", f"서강대 주소가 아닌 사진은 내려받지 않습니다. ({host})")
        r = self._get(url, headers={"Accept": "image/*,*/*;q=0.8"})
        ctype = r.headers.get("content-type", "").split(";")[0].strip().lower()
        if not ctype.startswith("image/") or not r.content:
            raise CollectError("bad_response", f"사진 대신 다른 내용이 내려왔습니다. ({ctype or '알 수 없음'})")
        return r.content, ctype
