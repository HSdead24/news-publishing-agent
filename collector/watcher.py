"""신규 기사 정기 감시.

- 서강 뉴스·서강 피플·연구 성과를 게시판별로 각각 조회한다. 한 게시판이 실패해도 나머지는 계속한다.
- 게시판마다 최초 실행 시각(baseline)을 저장하고, 그 시각 이후에 게시된 기사만 '신규'로 센다.
- 마지막 성공 시각도 저장해, 재시작하거나 한동안 멈췄다가 다시 돌아도 놓친 구간부터 이어서 본다.
- 이미 저장된 기사(기간 검색 등으로 먼저 발견)는 신규로 중복 집계하지 않는다.
"""
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone

from common.config import Settings, get_settings
from common.logging import get_logger
from common.models import ArticleSummary, Board
from common.store import Store

from .client import CollectError, SogangClient
from .parser import CONFIG_BY_BOARD, parse_list_item

log = get_logger("collector.watcher")
KST = timezone(timedelta(hours=9))
MAX_PAGES = 20
OVERLAP = timedelta(hours=1)  # 마지막 성공 시각보다 조금 앞부터 봐서 경계에서 놓치지 않게 한다


@dataclass
class WatchResult:
    new: list[ArticleSummary] = field(default_factory=list)
    error: str | None = None


class Watcher:
    def __init__(self, client: SogangClient | None = None, store: Store | None = None,
                 settings: Settings | None = None, clock=None, page_size: int = 15):
        self.settings = settings or get_settings()
        self.client = client or SogangClient(self.settings)
        self.store = store or Store(self.settings.db_path)
        self.clock = clock or (lambda: datetime.now(KST))
        self.page_size = page_size

    def run_once(self) -> dict[Board, WatchResult]:
        results: dict[Board, WatchResult] = {}
        for board in CONFIG_BY_BOARD:
            res = results[board] = WatchResult()
            try:
                res.new = self._check_board(board)
            except CollectError as e:
                res.error = f"{e.kind}: {e}"
                log.error("감시 실패 [%s]: %s", board.value, e)
        return results

    def _check_board(self, board: Board) -> list[ArticleSummary]:
        now = self.clock().isoformat(timespec="seconds")
        baseline = datetime.fromisoformat(self.store.init_watch(board.value, now))
        state = self.store.get_watch(board.value) or {}
        last_ok = datetime.fromisoformat(state["last_success_at"]) if state.get("last_success_at") else None
        scan_from = max(baseline, last_ok - OVERLAP) if last_ok else baseline

        new: list[ArticleSummary] = []
        newest_id = None
        for page in range(1, MAX_PAGES + 1):
            data = self.client.list_page(CONFIG_BY_BOARD[board], page, self.page_size)
            items = [parse_list_item(i) for i in data["list"]]
            for a in items:
                if newest_id is None:
                    newest_id = a.article_id
                if a.published_at and a.published_at >= baseline:
                    if self.store.upsert_article(a.article_id, a.url, a.board.value,
                                                 a.published_date.isoformat(), a.title_ko, source="watch"):
                        a.first_seen_at = datetime.fromisoformat(now)
                        new.append(a)
            # 이 페이지에 점검 시작 시각보다 오래된 글이 있으면 그 뒤는 이미 본 구간이다
            if not items or any(a.published_at and a.published_at < scan_from for a in items) \
                    or not data.get("hasNextPage"):
                break
        self.store.mark_watch_success(board.value, newest_id, now)
        if new:
            log.info("신규 기사 [%s] %d건: %s", board.value, len(new), [a.article_id for a in new])
        return new

    def run_forever(self, interval: int | None = None, sleep=time.sleep) -> None:
        interval = interval or self.settings.watch_interval_sec
        log.info("정기 감시 시작 (%d초 간격)", interval)
        while True:
            self.run_once()
            sleep(interval)
