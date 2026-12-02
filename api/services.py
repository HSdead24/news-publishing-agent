"""API가 쓰는 객체들을 한곳에 모은다. 테스트에서는 가짜 객체를 넣어 만들 수 있다."""
import threading
from dataclasses import dataclass, field
from datetime import datetime
from typing import Callable

from collector.service import CollectorService
from collector.watcher import Watcher
from common.config import Settings, get_settings
from common.logging import get_logger
from common.store import KST, Store
from glossary.confirmed import ConfirmedTerms
from glossary.manager import GlossaryManager
from glossary.matcher import Glossary
from publisher.service import Publisher
from translation.factory import make_proofreader, make_translator
from translation.pipeline import TranslationPipeline

from .jobs import JobManager

log = get_logger("api")


@dataclass
class Services:
    settings: Settings
    store: Store
    collector: CollectorService
    watcher: Watcher
    glossary: GlossaryManager
    jobs: JobManager
    # 키가 필요한 것은 쓰는 순간에 만든다 → 키가 없어도 서버는 켜지고, 그 기능을 쓸 때 안내 메시지가 나온다
    pipeline_factory: Callable[[bool], TranslationPipeline]
    publisher_factory: Callable[[], Publisher]
    last_watch: dict = field(default_factory=dict)
    watch_lock: threading.Lock = field(default_factory=threading.Lock)
    confirmed: ConfirmedTerms | None = None  # 담당자가 확인한 명칭 (없으면 같은 저장소·용어표로 만든다)

    def __post_init__(self):
        if self.confirmed is None:
            self.confirmed = ConfirmedTerms(self.store, Glossary(self.glossary.path))

    @classmethod
    def build(cls, settings: Settings | None = None) -> "Services":
        s = settings or get_settings()
        store = Store(s.db_path)
        collector = CollectorService(store=store, settings=s)

        def pipeline_factory(skip_proofread: bool = False) -> TranslationPipeline:
            return TranslationPipeline(make_translator(s), None if skip_proofread else make_proofreader(s), store,
                                       settings=s)

        return cls(settings=s, store=store, collector=collector, watcher=Watcher(collector.client, store, s),
                   glossary=GlossaryManager(s), jobs=JobManager(),
                   pipeline_factory=pipeline_factory, publisher_factory=lambda: Publisher(store=store, settings=s))

    # --- 정기 감시 ---------------------------------------------
    def run_watch_once(self) -> dict:
        """세 게시판을 한 번 확인하고 결과를 기억해 둔다. 동시에 두 번 돌지 않는다."""
        with self.watch_lock:
            results = self.watcher.run_once()
            now = datetime.now(KST).isoformat(timespec="seconds")
            for board, r in results.items():
                self.last_watch[board.value] = {"checked_at": now, "new": len(r.new), "error": r.error}
            return {b.value: {"new": [a.model_dump(mode="json") for a in r.new], "error": r.error}
                    for b, r in results.items()}

    def watch_loop(self, stop: threading.Event) -> None:
        interval = self.settings.watch_interval_sec
        log.info("정기 감시 시작 (%d초 간격)", interval)
        while not stop.is_set():
            try:
                self.run_watch_once()
            except Exception:  # noqa: BLE001  감시가 한 번 실패해도 계속 돈다
                log.exception("정기 감시 중 오류")
            stop.wait(interval)
