"""기사 유형 탐색: `python -m collector scan`

최근 기사들의 상세를 받아(사진은 내려받지 않음) 어떤 유형이 있는지 한눈에 보여 주고, 번역을 시험해 볼 만한
기사(표·영상이 있는 기사, 사진이 많은 기사, 캡션이 없는 사진이 있는 기사, 아주 긴 기사 등)를 골라 준다.
시험 데이터는 임시 저장소에만 쓰고 실제 DB는 건드리지 않는다. 읽기 전용이며 요청은 기사 수만큼(약 40번) 든다.
"""
import tempfile
from dataclasses import dataclass, field, replace
from datetime import date, datetime, timedelta
from pathlib import Path

from common.config import Settings, get_settings
from common.models import CollectedArticle
from common.store import KST, Store

from .client import CollectError, SogangClient
from .parser import parse_detail
from .service import CollectorService


@dataclass
class Row:
    article_id: str
    board: str
    published: str
    title: str
    chars: int
    photos: int
    captions: int
    tables: int
    embeds: int
    linked_photos: int
    warnings: list[str] = field(default_factory=list)
    error: str | None = None


def features(a: CollectedArticle) -> dict:
    body = a.body_html
    return {"chars": len(body), "photos": len(a.photos), "captions": sum(1 for p in a.photos if p.caption_ko),
            "tables": body.count("<table"),
            "embeds": body.count("<iframe") + sum(1 for w in a.warnings if "임베드" in w),
            "linked_photos": sum(1 for p in a.photos if p.link), "warnings": list(a.warnings)}


def scan(client: SogangClient, settings: Settings, date_from: date, date_to: date, limit: int = 60, out=print) -> list[Row]:
    tmp = Path(tempfile.mkdtemp(prefix="collector-scan-"))
    svc = CollectorService(client, Store(tmp / "scan.db"), replace(settings, data_dir=tmp))
    found = svc.search(date_from, date_to)[:limit]
    rows: list[Row] = []
    for i, s in enumerate(found, 1):
        try:
            f = features(parse_detail(client.get_detail(s.article_id)))
            rows.append(Row(s.article_id, s.board.value, s.published_date.isoformat(), s.title_ko, **f))
        except CollectError as e:
            rows.append(Row(s.article_id, s.board.value, s.published_date.isoformat(), s.title_ko, 0, 0, 0, 0, 0, 0,
                            error=f"{e.kind}: {e}"))
        if i % 10 == 0:
            out(f"  ... {i}/{len(found)}건 확인")
    return rows


def pick_candidates(rows: list[Row]) -> list[tuple[str, list[Row]]]:
    ok = [r for r in rows if not r.error]
    groups = [
        ("표가 있는 기사", [r for r in ok if r.tables]),
        ("영상·임베드가 있는 기사", [r for r in ok if r.embeds]),
        ("사진이 6장 이상인 기사", sorted((r for r in ok if r.photos >= 6), key=lambda r: -r.photos)),
        ("캡션이 없는 사진이 있는 기사", [r for r in ok if r.photos and r.captions < r.photos]),
        ("링크로 감싼 사진이 있는 기사", [r for r in ok if r.linked_photos]),
        ("본문이 긴 기사(상위)", sorted(ok, key=lambda r: -r.chars)[:3]),
        ("수집 경고가 있는 기사", [r for r in ok if r.warnings]),
        ("수집에 실패한 기사", [r for r in rows if r.error]),
    ]
    return [(name, rs[:4]) for name, rs in groups if rs]


def format_report(rows: list[Row]) -> str:
    lines = [f"기사 {len(rows)}건 확인", ""]
    for r in rows:
        if r.error:
            lines.append(f"{r.article_id} {r.board:8} {r.published} ✘ {r.error}")
        else:
            extra = "".join([f" 표{r.tables}" if r.tables else "", f" 영상{r.embeds}" if r.embeds else "",
                             f" 링크사진{r.linked_photos}" if r.linked_photos else "", f" 경고{len(r.warnings)}" if r.warnings else ""])
            lines.append(f"{r.article_id} {r.board:8} {r.published} 본문{r.chars:>5}자 사진{r.photos}(캡션{r.captions}){extra}  {r.title[:34]}")
    lines += ["", "── 번역을 시험해 볼 만한 기사 ──"]
    picks = pick_candidates(rows)
    if not picks:
        lines.append("  특이한 유형이 없습니다 (모두 문단·사진·캡션만 있는 기사).")
    for name, rs in picks:
        lines.append(f"[{name}]")
        lines += [f"  {r.article_id} ({r.board}) {r.title[:40]}" + (f"  ← {r.warnings[0]}" if r.warnings else "") for r in rs]
    lines += ["", "시험: python -m translation run <기사번호> --summary"]
    return "\n".join(lines)


def main_scan(date_from: date | None, date_to: date | None, limit: int) -> int:
    s = get_settings()
    today = datetime.now(KST).date()
    date_to = date_to or today
    date_from = date_from or date_to - timedelta(days=30)
    print(f"기사 유형을 탐색합니다 ({date_from} ~ {date_to}, 읽기 전용)...\n")
    rows = scan(SogangClient(s), s, date_from, date_to, limit)
    print(format_report(rows))
    return 0
