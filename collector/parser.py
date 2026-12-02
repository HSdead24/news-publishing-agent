"""서강대 API 응답 해석 (네트워크 없음).

- 목록 항목 → ArticleSummary
- 상세 응답 → CollectedArticle: 본문 HTML을 정제하고(합의사항 2-10~2-13) 사진·캡션을 분리한다.

본문 정제 규칙
- 인라인 스타일·span·`&nbsp;`만 든 빈 문단 제거. 문단/굵게/기울임/링크/목록/표/제목은 유지.
- 사진은 <figure data-photo-id="pN"><img src=절대주소><figcaption>…</figcaption></figure>.
  사진 바로 다음의 `▲`로 시작하는 문단이 캡션(▲ 기호는 뗀다). `<br>`로 나뉜 캡션도 한 문장으로 합친다.
- 표·허용된 영상(YouTube/Vimeo)은 유지. 그 밖의 영상·소리는 링크로 남긴다. 변환은 warnings에 기록.
- 내용이 아닌 script/style 등만 제거한다. 제목 문단과 ※ 안내 문단은 원문 그대로 둔다.
"""
import html
import re
from datetime import datetime, timedelta, timezone
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Comment, NavigableString, Tag

from common.models import ArticleSummary, Board, CollectedArticle, Photo

from .client import CollectError

KST = timezone(timedelta(hours=9))
SITE = "https://www.sogang.ac.kr"

BOARD_BY_CONFIG = {143: Board.NEWS, 610: Board.PEOPLE, 58: Board.RESEARCH}
CONFIG_BY_BOARD = {v: k for k, v in BOARD_BY_CONFIG.items()}

CAPTION_MARK = "▲"
SAFE_SCHEMES = ("http://", "https://", "mailto:", "tel:")
VIDEO_HOSTS = {"www.youtube.com", "youtube.com", "www.youtube-nocookie.com", "player.vimeo.com"}
DROP_TAGS = {"script", "style", "noscript", "form", "input", "button", "select", "textarea", "link", "meta"}
HEADINGS = {"h1": "h2", "h2": "h2", "h3": "h3", "h4": "h4", "h5": "h4", "h6": "h4"}
CONTAINERS = {"div", "section", "article", "main", "figure"}
BLOCKS = {"p", "ul", "ol", "table", "blockquote", "hr", "iframe", "video", "audio", "img", "pre",
          *HEADINGS, *CONTAINERS}
MEDIA = ["img", "iframe", "video", "audio"]
_WS = re.compile(r"[\s ]+")


def article_url(pk_id) -> str:
    return f"{SITE}/ko/detail/{pk_id}"


def parse_reg_date(value) -> datetime:
    """`20261202161041`(yyyyMMddHHmmss, KST) → datetime."""
    try:
        return datetime.strptime(str(value), "%Y%m%d%H%M%S").replace(tzinfo=KST)
    except (ValueError, TypeError):
        raise CollectError("bad_response", f"게시일 형식을 해석할 수 없습니다. ({value!r})")


def board_for(config_id) -> Board:
    try:
        return BOARD_BY_CONFIG[int(config_id)]
    except (KeyError, TypeError, ValueError):
        raise CollectError("bad_response", f"알 수 없는 게시판입니다. (configId {config_id!r})")


def _norm(text: str) -> str:
    return _WS.sub(" ", text.replace("​", ""))


def parse_list_item(item: dict) -> ArticleSummary:
    for key in ("pkId", "regDate", "configId", "title"):
        if item.get(key) in (None, ""):
            raise CollectError("bad_response", f"목록 항목에 '{key}'가 없습니다.")
    published_at = parse_reg_date(item["regDate"])
    return ArticleSummary(
        article_id=str(item["pkId"]),
        url=article_url(item["pkId"]),
        board=board_for(item["configId"]),
        published_date=published_at.date(),
        published_at=published_at,
        title_ko=_norm(str(item["title"])).strip(),
    )


# --- 본문 정제 --------------------------------------------------
class _Ctx:
    def __init__(self):
        self.photos: list[Photo] = []
        self.warnings: list[str] = []

    def warn(self, msg: str) -> None:
        if msg not in self.warnings:
            self.warnings.append(msg)


def _abs(url: str) -> str:
    if url.startswith("//"):
        url = "https:" + url
    return urljoin(SITE + "/", url)


def _inline(node: Tag, ctx: _Ctx) -> str:
    out: list[str] = []
    for ch in node.children:
        if isinstance(ch, Comment):
            continue
        if isinstance(ch, NavigableString):
            out.append(html.escape(_norm(str(ch)), quote=False))
            continue
        if not isinstance(ch, Tag):
            continue
        n = ch.name
        if n in DROP_TAGS:
            ctx.warn(f"<{n}> 요소는 내용이 아니어서 제외")
            continue
        if n == "br":
            out.append("<br>")
            continue
        inner = _inline(ch, ctx)
        if n in ("strong", "b"):
            out.append(f"<strong>{inner}</strong>" if inner.strip() else inner)
        elif n in ("em", "i"):
            out.append(f"<em>{inner}</em>" if inner.strip() else inner)
        elif n in ("sup", "sub"):
            out.append(f"<{n}>{inner}</{n}>")
        elif n == "a":
            href = (ch.get("href") or "").strip()
            if href.startswith("/"):
                href = _abs(href)
            if href.lower().startswith(SAFE_SCHEMES):
                out.append(f'<a href="{html.escape(href, quote=True)}">{inner}</a>')
            else:
                out.append(inner)
                if href:
                    ctx.warn("허용되지 않는 주소(예: javascript:)의 링크는 글자만 남김")
        elif n in ("p", "div", "li"):
            out.append(inner + "<br>")
        else:  # span, font, u 등 서식 태그는 벗겨낸다
            out.append(inner)
    return "".join(out)


def _tidy(fragment: str) -> str:
    s = re.sub(r" {2,}", " ", fragment)
    s = re.sub(r"(<br>\s*)+$", "", s)
    s = re.sub(r"^(\s*<br>)+", "", s)
    return s.strip()


def _is_empty(node) -> bool:
    if isinstance(node, str):
        return not _norm(node).strip()
    if node.find(MEDIA + ["table"]):
        return False
    return not _norm(node.get_text()).strip()


def _flatten(parent: Tag) -> list:
    res: list = []
    for ch in parent.children:
        if isinstance(ch, Comment):
            continue
        if isinstance(ch, NavigableString):
            if _norm(str(ch)).strip():
                res.append(str(ch))
            continue
        if ch.name in CONTAINERS and any(isinstance(c, Tag) and c.name in BLOCKS for c in ch.children):
            res.extend(_flatten(ch))
        else:
            res.append(ch)
    return res


def _caption_text(node: Tag) -> str:
    for br in node.find_all("br"):
        br.replace_with(" ")
    text = _norm(node.get_text()).strip()
    return text[len(CAPTION_MARK):].strip() if text.startswith(CAPTION_MARK) else text


def _is_caption(node) -> bool:
    return isinstance(node, Tag) and node.name in ("p", "div") and not node.find(MEDIA) \
        and _norm(node.get_text()).strip().startswith(CAPTION_MARK)


def _photo_from(img: Tag, ctx: _Ctx, link: str | None = None) -> Photo | None:
    src = (img.get("src") or "").strip()
    if not src:
        return None
    if src.lower().startswith("data:"):
        ctx.warn("본문에 포함된 인라인(data:) 사진은 수집하지 못함")
        return None
    photo = Photo(photo_id=f"p{len(ctx.photos) + 1}", source_url=_abs(src), position=len(ctx.photos) + 1, link=link)
    ctx.photos.append(photo)
    return photo


def _embed(node: Tag, ctx: _Ctx) -> str:
    src = node.get("src")
    if not src:
        source = node.find("source")
        src = source.get("src") if source else ""
    if not src:
        ctx.warn(f"<{node.name}>에 주소가 없어 수집하지 못함")
        return ""
    src = _abs(src)
    esc = html.escape(src, quote=True)
    if node.name == "iframe" and urlparse(src).hostname in VIDEO_HOSTS:
        return f'<iframe src="{esc}" allowfullscreen></iframe>'
    ctx.warn(f"<{node.name}> 임베드({urlparse(src).hostname})는 링크로 바꿈")
    return f'<p><a href="{esc}">{esc}</a></p>'


def _table(node: Tag, ctx: _Ctx) -> str:
    ctx.warn("표가 포함되어 있음 (구조 유지)")
    rows = []
    for tr in node.find_all("tr"):
        cells = []
        for c in tr.find_all(["th", "td"], recursive=False):
            attrs = "".join(f' {a}="{c.get(a)}"' for a in ("colspan", "rowspan") if str(c.get(a, "")).isdigit())
            cells.append(f"<{c.name}{attrs}>{_tidy(_inline(c, ctx))}</{c.name}>")
        rows.append("<tr>" + "".join(cells) + "</tr>")
    return "<table>" + "".join(rows) + "</table>"


def _render_figure(p: Photo) -> str:
    cap = f"<figcaption>{html.escape(p.caption_ko, quote=False)}</figcaption>" if p.caption_ko else ""
    link = f' data-link="{html.escape(p.link, quote=True)}"' if p.link else ""
    return f'<figure data-photo-id="{p.photo_id}"{link}><img src="{html.escape(p.source_url, quote=True)}">{cap}</figure>'


def clean_body(content: str, ctx: _Ctx) -> str:
    soup = BeautifulSoup(content or "", "html.parser")
    blocks = _flatten(soup)
    parts: list = []  # str 또는 Photo(나중에 figure로 렌더링)

    def take_caption(start: int, photo: Photo) -> int:
        j = start
        while j < len(blocks) and blocks[j] is not None and _is_empty(blocks[j]):
            j += 1
        if j < len(blocks) and _is_caption(blocks[j]):
            photo.caption_ko = _caption_text(blocks[j]) or None
            return j + 1
        return start

    i = 0
    while i < len(blocks):
        node = blocks[i]
        i += 1
        if isinstance(node, str):
            text = _tidy(html.escape(_norm(node), quote=False))
            if text:
                parts.append(f"<p>{text}</p>")
            continue
        name = node.name
        if name in DROP_TAGS:
            ctx.warn(f"<{name}> 요소는 내용이 아니어서 제외")
        elif name in HEADINGS:
            text = _tidy(_inline(node, ctx))
            if text:
                parts.append(f"<{HEADINGS[name]}>{text}</{HEADINGS[name]}>")
        elif name in ("ul", "ol"):
            items = [f"<li>{_tidy(_inline(li, ctx))}</li>" for li in node.find_all("li", recursive=False)]
            if items:
                parts.append(f"<{name}>{''.join(items)}</{name}>")
        elif name == "table":
            parts.append(_table(node, ctx))
        elif name == "hr":
            parts.append("<hr>")
        elif name == "blockquote":
            text = _tidy(_inline(node, ctx))
            if text:
                parts.append(f"<blockquote><p>{text}</p></blockquote>")
        elif name in ("iframe", "video", "audio"):
            parts.append(_embed(node, ctx))
        elif name == "img":
            photo = _photo_from(node, ctx)
            if photo:
                parts.append(photo)
                i = take_caption(i, photo)
        else:  # p, pre, 기타 → 문단. 사진·영상·표가 섞여 있으면 따로 뽑는다.
            media = node.find_all(MEDIA + ["table"])
            links: dict[int, str | None] = {}
            for m in media:  # 사진이 링크로 감싸져 있으면(예: 기부 배너) 링크를 기억해 둔다
                if m.name == "img":
                    a = m.find_parent("a")
                    href = (a.get("href") or "").strip() if a else ""
                    href = _abs(href) if href.startswith("/") else href
                    links[id(m)] = href if href.lower().startswith(("http://", "https://")) else None
            for m in media:
                m.extract()
            visible = _norm(node.get_text()).strip()  # 사진을 뺀 뒤에 남은 글자
            has_img = any(m.name == "img" for m in media)
            # 사진과 같은 문단 안에 "▲ 설명"이 있으면 그것이 그 사진의 캡션이다 (사진 앞·뒤 순서와 상관없이)
            caption_here = has_img and visible.startswith(CAPTION_MARK)
            text = "" if (not visible or caption_here) else _tidy(_inline(node, ctx))
            if media and text:
                ctx.warn("한 문단에 글과 사진·영상이 섞여 있어 글을 먼저 배치함")
            if text:
                parts.append(f"<p>{text}</p>")
            last_photo = None
            for m in media:
                if m.name == "img":
                    photo = _photo_from(m, ctx, links.get(id(m)))
                    if photo:
                        parts.append(photo)
                        last_photo = photo
                elif m.name == "table":
                    parts.append(_table(m, ctx))
                else:
                    parts.append(_embed(m, ctx))
            if caption_here:
                if last_photo:
                    last_photo.caption_ko = _caption_text(node) or None
                else:  # 사진을 수집하지 못했으면(data: 이미지 등) 캡션은 일반 문단으로 남긴다
                    parts.append(f"<p>{_tidy(_inline(node, ctx))}</p>")
            if last_photo:
                if sum(1 for m in media if m.name == "img") > 1:
                    ctx.warn("한 문단에 사진이 여러 장이면 캡션은 마지막 사진에 붙임")
                if not last_photo.caption_ko:  # 같은 문단에 캡션이 없을 때만 다음 문단의 ▲를 캡션으로 본다
                    i = take_caption(i, last_photo)

    return "".join(_render_figure(p) if isinstance(p, Photo) else p for p in parts)


def parse_detail(data: dict) -> CollectedArticle:
    for key in ("pkId", "regDate", "configPkId", "title"):
        if data.get(key) in (None, ""):
            raise CollectError("bad_response", f"상세 응답에 '{key}'가 없습니다.")
    ctx = _Ctx()
    body = clean_body(data.get("content") or "", ctx)
    if not body and not ctx.photos:
        raise CollectError("bad_response", "기사 본문이 비어 있습니다. 서버가 오류 화면을 준 것일 수 있습니다.")
    return CollectedArticle(
        article_id=str(data["pkId"]),
        url=article_url(data["pkId"]),
        board=board_for(data["configPkId"]),
        title_ko=_norm(str(data["title"])).strip(),
        published_at=parse_reg_date(data["regDate"]),
        body_html=body,
        photos=ctx.photos,
        thumbnail_url=data.get("fileValue1"),
        warnings=ctx.warnings,
    )
