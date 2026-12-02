"""초안을 사람이 훑어보기 좋은 짧은 글로 요약한다. (`python -m translation run … --summary`)

전체 JSON은 국문·영문 본문이 겹쳐 길어서, 검토하거나 대화에 붙여 넣기에는 이쪽이 편하다.
확인이 필요한 명칭은 본문에서 [[c1: 임시 번역]] 으로 표시한다.
"""
import re

from bs4 import BeautifulSoup

from common.models import Draft

MAX_PARAGRAPH = 320


def _blocks(body_html: str) -> list[str]:
    soup = BeautifulSoup(body_html or "", "html.parser")
    for mark in soup.find_all("mark"):
        mark.replace_with(f"[[{mark.get('data-confirm-id', '?')}: {mark.get_text()}]]")
    out = []
    for t in soup.find_all(["p", "h2", "h3", "h4", "li"]):
        if t.find_parent("figure") is None and t.get_text(strip=True):
            out.append(re.sub(r"\s+", " ", t.get_text()).strip())
    return out


def format_summary(draft: Draft, warnings: list[str] | None = None, notes: list[str] | None = None) -> str:
    lines = [f"기사 {draft.article_id}",
             f"제목(국문): {draft.title_ko}",
             f"제목(영문): {re.sub(r'<[^>]+>', '', draft.title_en or '')}"
             + ("  ← 확인 표시 있음" if draft.title_en and "<mark" in draft.title_en else "")]
    for n in draft.notices:
        lines.append(f"⚠ {n}")
    warnings = warnings or []
    lines.append(f"\n[수집 경고 {len(warnings)}건]" + ("" if not warnings else "\n  " + "\n  ".join(warnings)))

    lines.append(f"\n[사진 {len(draft.photos)}장]")
    for p in draft.photos:
        cap = f"{p.caption_ko} → {p.caption_en}" if p.caption_ko else "(캡션 없음)"
        lines.append(f"  {p.photo_id}: {cap}" + (f"  [링크 {p.link}]" if p.link else ""))

    lines.append(f"\n[담당자 확인 항목 {len(draft.confirm_items)}건]")
    for c in draft.confirm_items:
        lines.append(f"  {c.id} {c.term_ko} ({c.reason}) 후보: {', '.join(c.candidates) or '-'}")

    if notes:
        lines.append(f"\n[교정·검사 메모 {len(notes)}건]")
        lines += [f"  {n[:200]}" for n in notes]

    blocks = _blocks(draft.body_en or "")
    lines.append(f"\n[영문 본문 {len(blocks)}문단]")
    for i, b in enumerate(blocks, 1):
        lines.append(f" {i:>2}. " + (b if len(b) <= MAX_PARAGRAPH else b[:MAX_PARAGRAPH] + "…"))
    return "\n".join(lines)
