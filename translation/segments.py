"""본문 HTML을 번역 단위(문단·제목·목록 항목·표 칸·캡션)로 나누고, 번역문으로 다시 조립한다.

사진(<figure><img>)·영상·구분선 같은 구조는 손대지 않고 글이 있는 곳만 번역 대상으로 삼는다.
모델에는 "번호 + 안쪽 HTML(굵게·링크 등 인라인 태그 포함)"만 보내고 같은 번호로 받으므로,
구조가 깨지거나 문단이 빠진 것을 코드로 검사할 수 있다.
"""
import html
import re
from dataclasses import dataclass

from bs4 import BeautifulSoup, Tag
from bs4.dammit import EntitySubstitution
from bs4.formatter import HTMLFormatter

INLINE_OK = {"strong", "em", "a", "br", "sup", "sub"}
SAFE_HREF = ("http://", "https://", "mailto:", "tel:")
TEXT_BLOCKS = {"p", "h2", "h3", "h4"}
# &, <, >만 이스케이프하고 <img>처럼 닫는 슬래시 없는 HTML로 출력한다 (contracts/ 샘플과 같은 형식)
FMT = HTMLFormatter(entity_substitution=EntitySubstitution.substitute_xml, void_element_close_prefix=None)


@dataclass
class Segment:
    id: str
    html: str  # 안쪽 HTML


class BodyDoc:
    def __init__(self, body_html: str):
        self.soup = BeautifulSoup(body_html or "", "html.parser")
        self._targets: list[tuple[str, Tag]] = []
        for child in self.soup.contents:
            if isinstance(child, Tag):
                self._collect(child)

    def _add(self, tag: Tag) -> None:
        if tag.get_text(strip=True):
            self._targets.append((f"s{len(self._targets) + 1}", tag))

    def _collect(self, tag: Tag) -> None:
        n = tag.name
        if n in TEXT_BLOCKS:
            self._add(tag)
        elif n in ("ul", "ol"):
            for li in tag.find_all("li"):
                self._add(li)
        elif n == "blockquote":
            ps = tag.find_all("p") or [tag]
            for p in ps:
                self._add(p)
        elif n == "table":
            for cell in tag.find_all(["th", "td"]):
                self._add(cell)
        elif n == "figure":
            cap = tag.find("figcaption")
            if cap:
                self._add(cap)
        # img, iframe, hr 등은 번역 대상이 아니다

    @property
    def segments(self) -> list[Segment]:
        return [Segment(sid, tag.decode_contents()) for sid, tag in self._targets]

    def captions(self) -> dict[str, str]:
        """photo_id → figcaption의 현재 글자(태그 제외)."""
        out = {}
        for fig in self.soup.find_all("figure"):
            cap = fig.find("figcaption")
            if fig.get("data-photo-id") and cap:
                out[fig["data-photo-id"]] = cap.get_text().strip()
        return out

    def render(self, translations: dict[str, str]) -> str:
        """번역문을 같은 자리에 넣은 HTML. translations에 없는 번호는 원문 그대로 둔다."""
        for sid, tag in self._targets:
            if sid in translations:
                _replace_inner(tag, sanitize_inline(translations[sid]))
        return self.soup.decode(formatter=FMT)

    def mark_terms(self, mapping: dict[str, str]) -> set[str]:
        """영문 본문에서 임시 번역(mapping 키)을 <mark data-confirm-id=값>으로 감싼다. 찾은 id들을 돌려준다."""
        found: set[str] = set()
        for _, tag in self._targets:
            for node in list(tag.find_all(string=True)):
                text = str(node)
                new, hit = mark_in_text(text, mapping)
                if hit:
                    found |= hit
                    node.replace_with(BeautifulSoup(new, "html.parser"))
        return found


def mark_in_text(text: str, mapping: dict[str, str]) -> tuple[str, set[str]]:
    """일반 글자(text)에서 mapping 키를 찾아 mark로 감싼 HTML과 찾은 id를 돌려준다. 나머지는 이스케이프한다."""
    hits: set[str] = set()
    if not mapping:
        return html.escape(text, quote=False), hits
    pattern = re.compile("|".join(re.escape(k) for k in sorted(mapping, key=len, reverse=True)))
    out, pos = [], 0
    for m in pattern.finditer(text):
        out.append(html.escape(text[pos:m.start()], quote=False))
        cid = mapping[m.group(0)]
        hits.add(cid)
        out.append(f'<mark data-confirm-id="{cid}">{html.escape(m.group(0), quote=False)}</mark>')
        pos = m.end()
    out.append(html.escape(text[pos:], quote=False))
    return "".join(out), hits


def _replace_inner(tag: Tag, fragment: str) -> None:
    tag.clear()
    for node in list(BeautifulSoup(fragment, "html.parser").contents):
        tag.append(node.extract())


def sanitize_inline(fragment: str) -> str:
    """모델이 돌려준 조각에서 허용된 인라인 태그만 남긴다. (굵게·기울임·링크·줄바꿈·위/아래 첨자)"""
    soup = BeautifulSoup(fragment or "", "html.parser")
    for tag in soup.find_all(["script", "style"]):
        tag.decompose()  # 실행 코드·스타일은 내용째로 버린다
    for tag in list(soup.find_all(True)):
        tag.name = {"b": "strong", "i": "em"}.get(tag.name, tag.name)
        if tag.name not in INLINE_OK:
            tag.unwrap()
            continue
        href = tag.get("href", "") if tag.name == "a" else None
        tag.attrs = {}
        if tag.name == "a":
            if href and href.lower().startswith(SAFE_HREF):
                tag["href"] = href
            else:
                tag.unwrap()
    return soup.decode(formatter=FMT)


def inline_tags(fragment: str) -> tuple[list[str], list[str]]:
    """(태그 이름 목록, 링크 주소 목록). 번역 전후 비교용."""
    soup = BeautifulSoup(fragment or "", "html.parser")
    return [t.name for t in soup.find_all(True)], [a.get("href", "") for a in soup.find_all("a")]


def plain_text(fragment: str) -> str:
    return BeautifulSoup(fragment or "", "html.parser").get_text()
