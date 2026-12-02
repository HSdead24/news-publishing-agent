"""수집 기능 모음: 기간 검색, 기사 가져오기.

- 모든 기사는 원문 기사 ID(pkId)로 한 줄만 저장한다 → 기간 검색과 정기 감시가 같은 기사를 발견해도 중복되지 않는다.
- 기사 가져오기는 단계 결과('detail')를 저장해 두어, 다시 실행하면 이미 받은 것은 건너뛴다.
"""
from datetime import date, timedelta

from common.config import Settings, get_settings
from common.logging import get_logger
from common.models import ArticleSummary, ArticleStatus, Board, CollectedArticle
from common.store import Store

from .client import CollectError, SogangClient
from .images import download_photos, resolve_local
from .parser import CONFIG_BY_BOARD, parse_detail, parse_list_item

log = get_logger("collector")

MAX_RANGE_DAYS = 31
MAX_PAGES = 200  # 무한 반복 방지


class CollectorService:
    def __init__(self, client: SogangClient | None = None, store: Store | None = None,
                 settings: Settings | None = None, page_size: int = 15):
        self.settings = settings or get_settings()
        self.client = client or SogangClient(self.settings)
        self.store = store or Store(self.settings.db_path)
        self.page_size = page_size

    # --- 기간 검색 ----------------------------------------------
    def search(self, date_from: date, date_to: date, boards: list[Board] | None = None) -> list[ArticleSummary]:
        """KST 원문 게시일이 [date_from, date_to](양끝 포함)인 기사를 최신순으로 돌려준다."""
        if date_from > date_to:
            raise ValueError("시작일이 종료일보다 늦습니다.")
        if (date_to - date_from) > timedelta(days=MAX_RANGE_DAYS - 1):
            raise ValueError(f"조회 기간은 최대 {MAX_RANGE_DAYS}일입니다.")
        boards = boards or list(CONFIG_BY_BOARD)
        found: dict[str, ArticleSummary] = {}
        for board in boards:  # 서버가 여러 게시판을 한 번에 돌려주지 않아 게시판별로 조회한다
            for a in self._search_board(board, date_from, date_to):
                found.setdefault(a.article_id, a)
        result = sorted(found.values(), key=lambda a: a.published_at or a.published_date, reverse=True)
        log.info("기간 검색 %s~%s: %d건", date_from, date_to, len(result))
        return result

    def _search_board(self, board: Board, date_from: date, date_to: date) -> list[ArticleSummary]:
        out: list[ArticleSummary] = []
        for page in range(1, MAX_PAGES + 1):
            data = self.client.list_page(CONFIG_BY_BOARD[board], page, self.page_size)
            items = [parse_list_item(i) for i in data["list"]]
            for a in items:
                if date_from <= a.published_date <= date_to:
                    out.append(a)
                    self.store.upsert_article(a.article_id, a.url, a.board.value,
                                              a.published_date.isoformat(), a.title_ko)
            # 최신순이므로, 한 페이지의 글이 모두 시작일보다 오래되면 더 볼 필요가 없다.
            # (일부만 오래된 경우는 상단 고정글 등으로 순서가 어긋났을 수 있어 계속 본다)
            if not items or all(a.published_date < date_from for a in items) or not data.get("hasNextPage"):
                break
        else:
            log.warning("[%s] 검색이 %d페이지에서 중단되었습니다.", board.value, MAX_PAGES)
        return out

    # --- 기사 가져오기 ------------------------------------------
    def fetch(self, article_id: str, force: bool = False) -> CollectedArticle:
        """본문·사진·캡션을 가져와 정제하고 사진을 내려받는다. 이미 끝난 기사는 저장된 결과를 쓴다.
        force=True면 저장된 수집 결과를 버리고 본문을 다시 정제한다(사진 파일은 이미 받은 것을 재사용)."""
        cached = None if force else self.store.get_stage(article_id, "detail")
        if cached:
            article = CollectedArticle.model_validate(cached)
            if all(p.local_path and resolve_local(p.local_path).exists() for p in article.photos):
                log.info("저장된 수집 결과 사용: %s", article_id)
                return article
        try:
            article = parse_detail(self.client.get_detail(article_id))
            if article.article_id != str(article_id):
                raise CollectError("bad_response", "요청한 기사와 다른 기사가 돌아왔습니다.")
            download_photos(self.client, article.article_id, article.photos, self.settings)
        except CollectError as e:
            self.store.save_stage(str(article_id), "detail", error=f"{e.kind}: {e}")
            raise
        if not self.store.get_article(article.article_id):
            self.store.upsert_article(article.article_id, article.url, article.board.value,
                                      article.published_at.date().isoformat(), article.title_ko, source="fetch")
        self.store.save_stage(article.article_id, "detail", article.model_dump(mode="json"))
        row = self.store.get_article(article.article_id)
        if row and row["status"] == ArticleStatus.COLLECTED.value:
            self.store.set_status(article.article_id, ArticleStatus.DETAIL_FETCHED.value)
        for w in article.warnings:
            log.warning("기사 %s: %s", article.article_id, w)
        return article
