"""승인본 → WordPress 글 내용.

- 사진(<figure data-photo-id>)은 WordPress에 올린 사진 주소로 바꾸고 이미지 블록 형식으로 감싼다.
- 글 끝에 보이지 않는 표시(HTML 주석)를 남겨 어느 기사·어느 승인본 버전인지 알 수 있게 한다
  → 재시도할 때 같은 글을 찾아 중복 생성을 막는 데 쓴다.
"""
import html
import re
from dataclasses import dataclass

from bs4 import BeautifulSoup

from translation.segments import FMT

from .client import PublishError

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


def render_content(article_id: str, version: int, body: str, media: dict[str, MediaRef]) -> str:
    if "data-confirm-id" in body:
        raise PublishError("not_approved", "본문에 담당자 확인이 필요한 표시가 남아 있어 게시할 수 없습니다.")
    soup = BeautifulSoup(body, "html.parser")
    for fig in soup.find_all("figure"):
        pid = fig.get("data-photo-id")
        ref = media.get(pid) if pid else None
        if not ref:
            raise PublishError("bad_response", f"본문의 사진 {pid}에 해당하는 업로드 결과가 없습니다.")
        cap = fig.find("figcaption")
        caption = cap.decode_contents() if cap else ""
        alt = html.escape(cap.get_text().strip(), quote=True) if cap else ""
        figcaption = f'<figcaption class="wp-element-caption">{caption}</figcaption>' if caption else ""
        block = (f'<!-- wp:image {{"id":{ref.id},"sizeSlug":"large","linkDestination":"none"}} -->'
                 f'<figure class="wp-block-image size-large"><img src="{html.escape(ref.url, quote=True)}" alt="{alt}" '
                 f'class="wp-image-{ref.id}">{figcaption}</figure><!-- /wp:image -->')
        fig.replace_with(BeautifulSoup(block, "html.parser"))
    return soup.decode(formatter=FMT) + "\n" + marker(article_id, version)
