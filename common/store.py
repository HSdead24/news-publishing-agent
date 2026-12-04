"""SQLite 저장소 (표준 sqlite3).

- articles       : 원문 기사 ID 기준 한 줄. 기간 검색과 정기 감시가 같은 기사를 발견해도 한 줄만 유지(중복 방지).
- stage_results  : 기사별·단계별 결과. 실패한 단계부터 재시도하기 위해 성공 결과를 보관한다.
- watch_state    : 게시판별 정기 감시 지점. 재시작해도 이어간다.
- publish_log    : 게시 시도 이력 (article_id, version 단위).
"""
import json
import sqlite3
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

from .config import get_settings

KST = timezone(timedelta(hours=9))

SCHEMA = """
CREATE TABLE IF NOT EXISTS articles (
    article_id    TEXT PRIMARY KEY,
    url           TEXT NOT NULL,
    board         TEXT NOT NULL,
    published_date TEXT NOT NULL,
    title_ko      TEXT NOT NULL,
    status        TEXT NOT NULL DEFAULT 'collected',
    source        TEXT NOT NULL DEFAULT 'search',  -- 처음 발견한 경로: search(기간 검색) | watch(정기 감시) | fetch(직접 가져오기)
    first_seen_at TEXT NOT NULL,
    updated_at    TEXT NOT NULL,
    translate_started_at TEXT,          -- 담당자가 번역을 요청한 시각 (요청한 적 없으면 NULL)
    translate_error      TEXT,          -- 마지막 번역 작업의 실패 안내 (다시 요청하면 지움)
    acknowledged_publish_id INTEGER     -- 담당자가 '확인 완료'한 게시 이력(publish_log.id)
);
CREATE TABLE IF NOT EXISTS stage_results (
    article_id TEXT NOT NULL,
    stage      TEXT NOT NULL,          -- detail | translate | proofread
    ok         INTEGER NOT NULL,       -- 1 성공, 0 실패
    payload    TEXT,                   -- JSON
    error      TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (article_id, stage)
);
CREATE TABLE IF NOT EXISTS watch_state (
    board           TEXT PRIMARY KEY,
    baseline_at     TEXT NOT NULL,    -- 최초 실행 시각: 이후 게시된 기사부터 집계
    last_success_at TEXT,
    last_article_id TEXT
);
CREATE TABLE IF NOT EXISTS publish_log (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    article_id TEXT NOT NULL,
    version    INTEGER NOT NULL,
    status     TEXT NOT NULL,          -- success | failed | unknown
    payload    TEXT,                   -- PublishResult JSON
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_publish_article ON publish_log (article_id, version);
CREATE TABLE IF NOT EXISTS approved_articles (
    article_id TEXT NOT NULL,
    version    INTEGER NOT NULL,
    payload    TEXT NOT NULL,          -- 게시 요청으로 받은 승인본(ApprovedArticle) JSON: '다시 게시'에 쓴다
    created_at TEXT NOT NULL,
    PRIMARY KEY (article_id, version)
);
CREATE TABLE IF NOT EXISTS app_state (
    key        TEXT PRIMARY KEY,       -- 서버를 다시 켜도 남아야 하는 작은 값 (예: watch_seen_at 신규 기사 화면을 본 시각)
    value      TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS confirmed_terms (
    term_ko      TEXT PRIMARY KEY,     -- 담당자가 영문명을 확인한 명칭 (직제기구표와 별개)
    en           TEXT NOT NULL,
    article_id   TEXT,                 -- 확인한 기사
    note         TEXT,
    confirmed_at TEXT NOT NULL,
    updated_at   TEXT NOT NULL
);
"""


def now_kst() -> str:
    return datetime.now(KST).isoformat(timespec="seconds")


class Store:
    def __init__(self, db_path: Path | None = None):
        self.db_path = Path(db_path) if db_path else get_settings().db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        with self._conn() as c:
            c.executescript(SCHEMA)
            cols = {r["name"] for r in c.execute("PRAGMA table_info(articles)")}
            if "source" not in cols:  # 이전 버전 DB 이전(migration)
                c.execute("ALTER TABLE articles ADD COLUMN source TEXT NOT NULL DEFAULT 'search'")
            for name, kind in (("translate_started_at", "TEXT"), ("translate_error", "TEXT"),
                               ("acknowledged_publish_id", "INTEGER")):
                if name not in cols:
                    c.execute(f"ALTER TABLE articles ADD COLUMN {name} {kind}")

    @contextmanager
    def _conn(self):
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")  # 웹앱·감시가 동시에 읽고 쓸 수 있게
        try:
            yield conn
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()

    # --- 기사 -------------------------------------------------
    def upsert_article(self, article_id: str, url: str, board: str,
                       published_date: str, title_ko: str, source: str = "search") -> bool:
        """기사를 저장한다. 처음 보는 기사면 True, 이미 있으면 False(기존 상태·발견 시각 유지)."""
        now = now_kst()
        with self._conn() as c:
            cur = c.execute(
                "INSERT OR IGNORE INTO articles "
                "(article_id,url,board,published_date,title_ko,source,first_seen_at,updated_at) "
                "VALUES (?,?,?,?,?,?,?,?)",
                (article_id, url, board, published_date, title_ko, source, now, now),
            )
            return cur.rowcount == 1

    def get_article(self, article_id: str) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM articles WHERE article_id=?", (article_id,)).fetchone()
            return dict(row) if row else None

    def set_status(self, article_id: str, status: str) -> None:
        with self._conn() as c:
            c.execute("UPDATE articles SET status=?, updated_at=? WHERE article_id=?",
                      (status, now_kst(), article_id))

    def mark_translate_started(self, article_id: str, keep: bool = False) -> None:
        """번역 요청 시각을 남기고 이전 실패 안내를 지운다. keep=True면 이미 남긴 시각은 바꾸지 않는다."""
        value = "COALESCE(translate_started_at, ?)" if keep else "?"
        with self._conn() as c:
            c.execute(f"UPDATE articles SET translate_started_at={value}, translate_error=NULL WHERE article_id=?",
                      (now_kst(), article_id))

    def set_translate_error(self, article_id: str, message: str) -> None:
        with self._conn() as c:
            c.execute("UPDATE articles SET translate_error=? WHERE article_id=?", (message, article_id))

    def acknowledge_publish(self, article_id: str, publish_id: int) -> None:
        with self._conn() as c:
            c.execute("UPDATE articles SET acknowledged_publish_id=? WHERE article_id=?", (publish_id, article_id))

    def draft_times(self) -> dict[str, str]:
        """초안이 있는 기사와 초안을 저장한 시각."""
        with self._conn() as c:
            return {r["article_id"]: r["updated_at"] for r in
                    c.execute("SELECT article_id, updated_at FROM stage_results WHERE stage='draft' AND ok=1")}

    def latest_publishes(self) -> dict[str, dict]:
        """기사별 가장 최근 게시 시도."""
        with self._conn() as c:
            rows = c.execute("SELECT * FROM publish_log WHERE id IN "
                             "(SELECT MAX(id) FROM publish_log GROUP BY article_id)").fetchall()
        return {r["article_id"]: {**dict(r), "payload": json.loads(r["payload"]) if r["payload"] else {}} for r in rows}

    def list_articles(self, status: str | None = None, source: str | None = None,
                      limit: int | None = None, seen_on: date | None = None,
                      unrequested: bool = False) -> list[dict]:
        where, args = [], []
        if unrequested:  # 번역을 요청한 적 없는 기사만
            where.append("translate_started_at IS NULL")
        if status:
            where.append("status=?")
            args.append(status)
        if source:
            where.append("source=?")
            args.append(source)
        if seen_on is not None:
            start = datetime.combine(seen_on, time.min, KST)
            where.append("first_seen_at >= ? AND first_seen_at < ?")
            args.extend((start.isoformat(), (start + timedelta(days=1)).isoformat()))
        sql = "SELECT * FROM articles" + (" WHERE " + " AND ".join(where) if where else "")
        sql += " ORDER BY published_date DESC, article_id DESC" + (f" LIMIT {int(limit)}" if limit else "")
        with self._conn() as c:
            return [dict(r) for r in c.execute(sql, args)]

    def count_articles(self, status: str, source: str | None = None, unrequested: bool = False) -> int:
        sql, args = "SELECT COUNT(*) FROM articles WHERE status=?", [status]
        if source:
            sql, args = sql + " AND source=?", args + [source]
        if unrequested:
            sql += " AND translate_started_at IS NULL"
        with self._conn() as c:
            return c.execute(sql, args).fetchone()[0]

    def draft_confirm_counts(self) -> dict[str, int]:
        """초안이 있는 기사별 담당자 확인 항목 개수(초안이 만들어질 때의 값). 초안이 없는 기사는 들어 있지 않다."""
        with self._conn() as c:
            rows = c.execute("SELECT article_id, payload FROM stage_results WHERE stage='draft' AND ok=1").fetchall()
        out = {}
        for r in rows:
            try:
                out[r["article_id"]] = len(json.loads(r["payload"]).get("confirm_items", []))
            except (TypeError, ValueError):
                continue
        return out

    def published_on(self, day_kst: str) -> int:
        """해당 날짜(KST, YYYY-MM-DD)에 게시에 성공한 고유 기사 수."""
        with self._conn() as c:
            return c.execute("SELECT COUNT(DISTINCT article_id) FROM publish_log "
                             "WHERE status='success' AND substr(created_at,1,10)=?", (day_kst,)).fetchone()[0]

    # --- 단계별 결과 ------------------------------------------
    def save_stage(self, article_id: str, stage: str, payload: dict | None = None,
                   error: str | None = None) -> None:
        ok = 0 if error else 1
        with self._conn() as c:
            c.execute(
                "INSERT INTO stage_results (article_id,stage,ok,payload,error,updated_at) "
                "VALUES (?,?,?,?,?,?) "
                "ON CONFLICT(article_id,stage) DO UPDATE SET "
                "ok=excluded.ok, payload=COALESCE(excluded.payload, payload), "
                "error=excluded.error, updated_at=excluded.updated_at",
                (article_id, stage, ok,
                 json.dumps(payload, ensure_ascii=False) if payload is not None else None,
                 error, now_kst()),
            )

    def get_stage(self, article_id: str, stage: str) -> dict | None:
        """성공한 단계의 payload를 돌려준다. 없거나 실패했으면 None → 그 단계부터 다시 한다."""
        with self._conn() as c:
            row = c.execute("SELECT * FROM stage_results WHERE article_id=? AND stage=? AND ok=1",
                            (article_id, stage)).fetchone()
        return json.loads(row["payload"]) if row and row["payload"] else None

    # --- 정기 감시 지점 ---------------------------------------
    def init_watch(self, board: str, now: str | None = None) -> str:
        """게시판의 기준 시각을 처음 한 번만 기록하고 돌려준다."""
        with self._conn() as c:
            c.execute("INSERT OR IGNORE INTO watch_state (board,baseline_at) VALUES (?,?)",
                      (board, now or now_kst()))
            return c.execute("SELECT baseline_at FROM watch_state WHERE board=?", (board,)).fetchone()[0]

    def mark_watch_success(self, board: str, last_article_id: str | None = None,
                           now: str | None = None) -> None:
        with self._conn() as c:
            c.execute("UPDATE watch_state SET last_success_at=?, "
                      "last_article_id=COALESCE(?, last_article_id) WHERE board=?",
                      (now or now_kst(), last_article_id, board))

    def get_watch(self, board: str) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM watch_state WHERE board=?", (board,)).fetchone()
            return dict(row) if row else None

    # --- 작은 설정값 -------------------------------------------
    def get_state(self, key: str) -> str | None:
        with self._conn() as c:
            row = c.execute("SELECT value FROM app_state WHERE key=?", (key,)).fetchone()
            return row["value"] if row else None

    def set_state(self, key: str, value: str) -> None:
        with self._conn() as c:
            c.execute("INSERT INTO app_state (key,value,updated_at) VALUES (?,?,?) "
                      "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                      (key, value, now_kst()))

    # --- 게시 이력 --------------------------------------------
    def log_publish(self, article_id: str, version: int, status: str, payload: dict) -> None:
        with self._conn() as c:
            c.execute("INSERT INTO publish_log (article_id,version,status,payload,created_at) "
                      "VALUES (?,?,?,?,?)",
                      (article_id, version, status, json.dumps(payload, ensure_ascii=False), now_kst()))

    def save_approved(self, article_id: str, version: int, payload: dict) -> None:
        with self._conn() as c:
            c.execute("INSERT OR REPLACE INTO approved_articles (article_id,version,payload,created_at) VALUES (?,?,?,?)",
                      (article_id, version, json.dumps(payload, ensure_ascii=False), now_kst()))

    def get_approved(self, article_id: str, version: int) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT payload FROM approved_articles WHERE article_id=? AND version=?",
                            (article_id, version)).fetchone()
        return json.loads(row["payload"]) if row else None

    def latest_success(self, article_id: str) -> dict | None:
        """마지막으로 성공한 게시의 PublishResult."""
        with self._conn() as c:
            row = c.execute("SELECT payload FROM publish_log WHERE article_id=? AND status='success' "
                            "ORDER BY id DESC LIMIT 1", (article_id,)).fetchone()
        return json.loads(row["payload"]) if row and row["payload"] else None

    def last_publish(self, article_id: str, version: int) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM publish_log WHERE article_id=? AND version=? "
                            "ORDER BY id DESC LIMIT 1", (article_id, version)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["payload"] = json.loads(d["payload"]) if d["payload"] else None
        return d

    # --- 담당자가 확인한 명칭 ------------------------------------
    def upsert_confirmed(self, term_ko: str, en: str, article_id: str | None = None, note: str | None = None) -> dict:
        now = now_kst()
        with self._conn() as c:
            row = c.execute("SELECT en FROM confirmed_terms WHERE term_ko=?", (term_ko,)).fetchone()
            if row:
                c.execute("UPDATE confirmed_terms SET en=?, article_id=COALESCE(?, article_id), note=COALESCE(?, note), "
                          "updated_at=? WHERE term_ko=?", (en, article_id, note, now, term_ko))
            else:
                c.execute("INSERT INTO confirmed_terms (term_ko,en,article_id,note,confirmed_at,updated_at) VALUES (?,?,?,?,?,?)",
                          (term_ko, en, article_id, note, now, now))
        return {"saved": True, "created": row is None, "term_ko": term_ko, "en": en,
                "previous_en": row["en"] if row and row["en"] != en else None}

    def get_confirmed(self, term_ko: str) -> dict | None:
        with self._conn() as c:
            row = c.execute("SELECT * FROM confirmed_terms WHERE term_ko=?", (term_ko,)).fetchone()
        return dict(row) if row else None

    def list_confirmed(self) -> list[dict]:
        with self._conn() as c:
            return [dict(r) for r in c.execute("SELECT * FROM confirmed_terms ORDER BY updated_at DESC, term_ko")]

    def delete_confirmed(self, term_ko: str) -> bool:
        with self._conn() as c:
            return c.execute("DELETE FROM confirmed_terms WHERE term_ko=?", (term_ko,)).rowcount > 0

    def latest_success_version(self, article_id: str) -> int | None:
        """게시에 성공한 가장 높은 승인본 버전."""
        with self._conn() as c:
            row = c.execute("SELECT MAX(version) FROM publish_log WHERE article_id=? AND status='success'",
                            (article_id,)).fetchone()
        return row[0]

    def latest_publish(self, article_id: str) -> dict | None:
        """버전과 상관없이 가장 최근 게시 시도."""
        with self._conn() as c:
            row = c.execute("SELECT * FROM publish_log WHERE article_id=? ORDER BY id DESC LIMIT 1",
                            (article_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["payload"] = json.loads(d["payload"]) if d["payload"] else None
        return d
