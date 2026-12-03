"""승인본 → WordPress 글 내용.

- 사진(<figure data-photo-id>)은 WordPress에 올린 사진 주소로 바꾸고 이미지 블록 형식으로 감싼다.
- 글 끝에 보이지 않는 표시(HTML 주석)를 남겨 어느 기사·어느 승인본 버전인지 알 수 있게 한다
  → 재시도할 때 같은 글을 찾아 중복 생성을 막는 데 쓴다.
"""
import html
import re
from dataclasses import dataclass
from urllib.parse import urlparse

from bs4 import BeautifulSoup

from translation.segments import FMT

from .client import PublishError

# 승인본 본문은 웹앱(편집기)에서 온다. 어떤 경로로든 스크립트가 WordPress 글에 저장되지 않게 게시 직전에 한 번 더 걸러 낸다.
IFRAME_HOSTS = {"www.youtube.com", "youtube.com", "www.youtube-nocookie.com", "player.vimeo.com"}
_DANGEROUS_TAGS = ["script", "style", "object", "embed", "form", "base", "meta", "link"]


def strip_dangerous(soup: BeautifulSoup) -> None:
    for tag in soup.find_all(_DANGEROUS_TAGS):
        tag.decompose()
    for tag in soup.find_all("iframe"):
        if urlparse(tag.get("src", "")).hostname not in IFRAME_HOSTS or not tag.get("src", "").startswith("https://"):
            tag.decompose()
    for tag in soup.find_all(True):
        for attr in list(tag.attrs):
            val = str(tag.attrs[attr]).strip().lower()
            if attr.lower().startswith("on") or (attr.lower() in ("href", "src", "action", "formaction")
                                                   and val.startswith(("javascript:", "vbscript:", "data:text/html"))):
                del tag.attrs[attr]


CAPTION_MARK = "▲"  # 게시글에서 캡션을 본문과 구분하는 표시. 웹앱 미리보기(style.css)와 맞춘다
MARKER = re.compile(r"<!--\s*sogang-news-agent:article_id=(\w+);version=(\d+)\s*-->")


@dataclass
class MediaRef:
    id: int
    url: str


def marker(article_id: str, version: int) -> str:
    return f"<!-- sogang-news-agent:article_id={article_id};version={version} -->"


def parse_marker(content_raw: str) -> tuple[str, int] | None:
    m = MARKER.search(content_raw or "")
    return (m.group(1), int(m.group(2))) if m else None


def plain_title(title: str) -> str:
    if "data-confirm-id" in title:
        raise PublishError("not_approved", "제목에 담당자 확인이 필요한 표시가 남아 있어 게시할 수 없습니다.")
    return BeautifulSoup(title, "html.parser").get_text().strip()


def caption_text(text: str) -> str:
    """캡션 비교용: 앞의 ▲ 표시와 공백을 뺀 글자."""
    return text.strip().removeprefix(CAPTION_MARK).strip()


def render_content(article_id: str, version: int, body: str, media: dict[str, MediaRef]) -> str:
    if "data-confirm-id" in body:
        raise PublishError("not_approved", "본문에 담당자 확인이 필요한 표시가 남아 있어 게시할 수 없습니다.")
    soup = BeautifulSoup(body, "html.parser")
    strip_dangerous(soup)
    for fig in soup.find_all("figure"):
        pid = fig.get("data-photo-id")
        ref = media.get(pid) if pid else None
        if not ref:
            raise PublishError("bad_response", f"본문의 사진 {pid}에 해당하는 업로드 결과가 없습니다.")
        cap = fig.find("figcaption")
        caption = cap.decode_contents() if cap else ""
        alt = html.escape(cap.get_text().strip(), quote=True) if cap else ""
        mark = "" if not caption or cap.get_text().strip().startswith(CAPTION_MARK) else f"{CAPTION_MARK} "
        figcaption = f'<figcaption class="wp-element-caption">{mark}{caption}</figcaption>' if caption else ""
        link = (fig.get("data-link") or "").strip()
        link = link if link.lower().startswith(("http://", "https://")) else ""  # 사진이 링크로 감싸져 있던 경우
        img = f'<img src="{html.escape(ref.url, quote=True)}" alt="{alt}" class="wp-image-{ref.id}">'
        if link:
            img = f'<a href="{html.escape(link, quote=True)}">{img}</a>'
        dest = "custom" if link else "none"
        block = (f'<!-- wp:image {{"id":{ref.id},"sizeSlug":"large","linkDestination":"{dest}"}} -->'
                 f'<figure class="wp-block-image size-large">{img}{figcaption}</figure><!-- /wp:image -->')
        fig.replace_with(BeautifulSoup(block, "html.parser"))
    return soup.decode(formatter=FMT) + "\n" + marker(article_id, version)
