"""실서버 점검: `python -m collector check`

서강대 홈페이지에 대해 우리 수집 코드가 가정한 것들이 실제로 맞는지 읽기 전용 요청으로 확인한다. (요청 약 25번, 몇십 초)
- 세 게시판의 목록, 2페이지 이후의 응답, 최신순 정렬(상단 고정글로 순서가 어긋나는지)
- 31일 기간 검색, 날짜 경계(하루 범위가 정확히 그날만 담는지)
- 게시판별 기사 상세(본문·사진·캡션 정제), 사진 내려받기, 없는 기사에 대한 응답
결과는 통과(✔)·주의(⚠)·실패(✘)로 보여 준다. 시험 데이터는 임시 저장소에만 쓰고 실제 DB는 건드리지 않는다.
"""
import tempfile
import time
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path

from common.config import Settings, get_settings
from common.store import KST, Store

from .client import CollectError, SogangClient
from .parser import CONFIG_BY_BOARD, parse_detail, parse_list_item
from .service import CollectorService

PAGE_SIZE = 15
BOARD_NAMES = {143: "서강 뉴스", 610: "서강 피플", 58: "연구 성과"}


@dataclass
class Check:
    name: str
    status: str   # ok | warn | fail
    detail: str


def run_checks(client: SogangClient, settings: Settings, today: date | None = None) -> list[Check]:
    today = today or datetime.now(KST).date()
    tmp = Path(tempfile.mkdtemp(prefix="collector-check-"))
    svc = CollectorService(client, Store(tmp / "check.db"), replace(settings, data_dir=tmp), page_size=PAGE_SIZE)
    out: list[Check] = []

    def add(name, status, detail):
        out.append(Check(name, status, detail))

    newest: dict[int, dict] = {}

    # 1. 연결과 목록 ------------------------------------------------------------------
    for cid, label in BOARD_NAMES.items():
        try:
            d = client.list_page(cid, 1, 3)
            items = d["list"]
            if not items:
                add(f"목록 1페이지 [{label}]", "warn", "글이 한 건도 없습니다.")
                continue
            newest[cid] = items[0]
            first = parse_list_item(items[0])
            add(f"목록 1페이지 [{label}]", "ok", f"전체 {d.get('total')}건, 최신 글 {first.published_date} ({first.article_id})")
        except CollectError as e:
            add(f"목록 1페이지 [{label}]", "fail", f"{e.kind}: {e}")
    if not newest:
        return out  # 연결 자체가 안 되면 더 볼 것이 없다

    # 2. 페이지 이동과 정렬 -------------------------------------------------------------
    cid = 143 if 143 in newest else next(iter(newest))
    label = BOARD_NAMES[cid]
    try:
        seen, last_reg, disorder, pages = set(), None, [], 0
        for page in range(1, 4):
            d = client.list_page(cid, page, PAGE_SIZE)
            pages += 1
            for raw in d["list"]:
                item = parse_list_item(raw)
                if item.article_id in seen:
                    disorder.append(f"중복 {item.article_id}")
                seen.add(item.article_id)
                if last_reg and item.published_at > last_reg:
                    disorder.append(f"{item.article_id}({item.published_date})가 앞 글보다 최신")
                last_reg = item.published_at
            if not d.get("hasNextPage"):
                break
        if disorder:
            add(f"페이지 이동·정렬 [{label}]", "warn",
                f"{pages}페이지에서 순서가 어긋난 곳: {'; '.join(disorder[:3])} → 상단 고정글일 수 있음. 검색 종료 조건은 이를 고려해 설계됨")
        else:
            add(f"페이지 이동·정렬 [{label}]", "ok", f"{pages}페이지 {len(seen)}건, 중복 없음, 최신순 유지")
    except CollectError as e:
        add(f"페이지 이동·정렬 [{label}]", "fail", f"{e.kind}: {e}")

    # 3. 31일 기간 검색 ----------------------------------------------------------------
    found = []
    try:
        d_from = today - timedelta(days=30)
        t0 = time.time()
        found = svc.search(d_from, today)
        bad = [a.article_id for a in found if not d_from <= a.published_date <= today]
        ids = [a.article_id for a in found]
        by_board = {b.value: sum(1 for a in found if a.board is b) for b in CONFIG_BY_BOARD}
        order_ok = all(x.published_at >= y.published_at for x, y in zip(found, found[1:]))
        if bad or len(ids) != len(set(ids)):
            add("31일 기간 검색", "fail", f"범위 밖 {bad[:3]} / 중복 {len(ids) - len(set(ids))}건")
        elif not found:
            add("31일 기간 검색", "warn", f"{d_from}~{today}에 기사가 0건입니다. (방학 등으로 실제로 없을 수도 있음)")
        else:
            add("31일 기간 검색", "ok" if order_ok else "warn",
                f"{len(found)}건 {by_board} ({time.time() - t0:.0f}초)" + ("" if order_ok else " — 최신순이 아님"))
    except (CollectError, ValueError) as e:
        add("31일 기간 검색", "fail", f"{getattr(e, 'kind', 'error')}: {e}")

    # 4. 날짜 경계 ---------------------------------------------------------------------
    if found:
        try:
            oldest = found[-1]
            day = oldest.published_date
            same = {a.article_id for a in svc.search(day, day)}
            before = {a.article_id for a in svc.search(day - timedelta(days=1), day - timedelta(days=1))}
            if oldest.article_id not in same:
                add("날짜 경계", "fail", f"{oldest.article_id}({day})가 {day} 하루 검색에 빠졌습니다.")
            elif oldest.article_id in before:
                add("날짜 경계", "fail", f"{oldest.article_id}({day})가 전날 검색에 들어왔습니다.")
            else:
                add("날짜 경계", "ok", f"{day} 하루 검색에 {oldest.article_id} 포함, 전날 검색에는 제외 (KST)")
        except (CollectError, ValueError) as e:
            add("날짜 경계", "fail", f"{getattr(e, 'kind', 'error')}: {e}")

    # 5. 게시판별 기사 상세 --------------------------------------------------------------
    photo_url = None
    for cid, raw in newest.items():
        label = BOARD_NAMES[cid]
        try:
            art = parse_detail(client.get_detail(raw["pkId"]))
            caps = sum(1 for p in art.photos if p.caption_ko)
            extra = f", 경고 {art.warnings}" if art.warnings else ""
            status = "ok" if art.body_html and (not art.photos or caps) else "warn"
            add(f"기사 상세 [{label}]", status,
                f"{art.article_id} 본문 {len(art.body_html)}자, 사진 {len(art.photos)}장(캡션 {caps}){extra}"
                + ("" if status == "ok" else " — 사진은 있는데 캡션이 하나도 없음: ▲ 규칙에 맞지 않는 기사일 수 있음"))
            photo_url = photo_url or (art.photos[0].source_url if art.photos else None)
        except CollectError as e:
            add(f"기사 상세 [{label}]", "fail", f"{e.kind}: {e}")

    # 6. 사진 내려받기 -----------------------------------------------------------------
    if photo_url:
        try:
            data, ctype = client.download(photo_url)
            add("사진 내려받기", "ok", f"{ctype}, {len(data):,}바이트")
        except CollectError as e:
            add("사진 내려받기", "fail", f"{e.kind}: {e}")

    # 7. 없는 기사 ----------------------------------------------------------------------
    try:
        client.get_detail(1)
        add("없는 기사 요청", "warn", "pkId=1이 오류 없이 돌아왔습니다. (삭제·비공개 글 판별은 응답의 del 필드에 의존)")
    except CollectError as e:
        add("없는 기사 요청", "ok", f"CollectError({e.kind})로 처리됨: {str(e)[:60]}")
    return out


SYMBOL = {"ok": "✔", "warn": "⚠", "fail": "✘"}


def format_report(checks: list[Check]) -> str:
    lines = [f"{SYMBOL[c.status]} {c.name}: {c.detail}" for c in checks]
    n = {s: sum(1 for c in checks if c.status == s) for s in SYMBOL}
    lines.append(f"\n요약: 통과 {n['ok']} · 주의 {n['warn']} · 실패 {n['fail']}")
    return "\n".join(lines)


def main_check(settings: Settings | None = None) -> int:
    s = settings or get_settings()
    client = SogangClient(s)
    print("서강대 홈페이지 점검을 시작합니다 (읽기 전용, 약 25번 요청)...\n")
    checks = run_checks(client, s)
    print(format_report(checks))
    return 1 if any(c.status == "fail" for c in checks) else 0
