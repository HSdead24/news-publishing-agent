"""담당자 웹앱(LSJ)이 부르는 HTTP 인터페이스.

실행:  python -m api            (또는 uvicorn api.main:create_app --factory --port 8000)
설명서: 서버를 켠 뒤 http://localhost:8000/docs  (요청 목록과 시험 호출) · docs/api.md
"""
import threading
from contextlib import asynccontextmanager
from datetime import date

from fastapi import FastAPI, File, Header, HTTPException, Query, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from collector.client import CollectError
from common.config import ConfigError, Settings, get_settings
from common.logging import get_logger, setup_logging
from common.models import ApprovedArticle, Board, Draft, PublishResult
from glossary.build import GlossaryError
from glossary.people_manager import MAX_PEOPLE_UPLOAD, PeopleManager
from publisher.client import PublishError
from translation.base import TranslateError

from .backend import LiveBackend, NotFound, SampleBackend, has_unseen
from .errors import error_info
from .services import Services

log = get_logger("api")

DESCRIPTION = """
서강대 국문 기사 영문 번역·게시 에이전트의 서버입니다. 담당자 웹앱이 이 주소들을 호출합니다.

> ## ⚠️ 샘플 모드 (`API_MODE=sample`) 안내 — 웹앱 개발자 필독
> 샘플 모드에서는 **실제 수집·번역·교정·게시를 하지 않고** `contracts/` 샘플을 돌려줍니다. API 키 없이 화면을 만들 때만 쓰세요.
> 지금 어느 모드인지는 **모든 응답의 `X-GY-Mode` 헤더**와 `GET /health`의 `mode`에서 확인할 수 있습니다.
> 시연 영상·제출물은 반드시 `live` 모드로 만들어야 합니다.
> 샘플 모드 전용 시험 장치: 요청 헤더 `X-Sample-Scenario`
> (번역 `fail` → 번역 실패 / 게시 `photo_only_fail`·`unknown` → 해당 실패 응답)

**오류 형식**: 실패하면 항상 `{"error": {"kind": "...", "message": "..."}}` 입니다. `message`는 담당자에게 그대로 보여줄 수 있는
설명이고 `kind`는 화면이 분기할 때 쓰는 코드입니다.

**오래 걸리는 작업**: 번역은 수십 초 걸립니다. `POST /articles/{id}/translate`가 작업 번호를 돌려주면
`GET /jobs/{job_id}`로 `status`가 `succeeded`/`failed`가 될 때까지 1~2초 간격으로 확인하세요.
""".strip()

class ConfirmedTermIn(BaseModel):
    term_ko: str
    en: str
    article_id: str | None = None
    note: str | None = None


class Acknowledge(BaseModel):
    publish_id: int


_LOCAL_ORIGINS = r"^(http://(localhost|127\.0\.0\.1)(:\d+)?|null)$"  # 로컬 웹앱과 Electron(file://, Origin: null)


def create_app(services: Services | None = None, settings: Settings | None = None) -> FastAPI:
    s = settings or (services.settings if services else get_settings())
    if s.api_mode not in ("live", "sample"):
        raise ValueError(f"API_MODE는 live 또는 sample이어야 합니다. (현재 값: {s.api_mode!r})")
    svc = services or Services.build(s)
    backend = SampleBackend(svc) if s.api_mode == "sample" else LiveBackend(svc)
    people = PeopleManager(s.data_dir, sample=s.api_mode == "sample")
    stop = threading.Event()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        setup_logging()
        if backend.mode == "sample":
            log.warning("=" * 70)
            log.warning("⚠ 샘플 모드로 실행 중입니다. 실제 수집·번역·게시를 하지 않습니다. (API_MODE=sample)")
            log.warning("=" * 70)
        elif s.watch_enabled:
            threading.Thread(target=svc.watch_loop, args=(stop,), name="watcher", daemon=True).start()
        yield
        stop.set()
        svc.jobs.shutdown()

    app = FastAPI(title="서강대 영문기사 번역·게시 에이전트 API", version="0.1.0", description=DESCRIPTION, lifespan=lifespan)
    extra = [o.strip() for o in s.api_cors_origins.split(",") if o.strip()]
    app.add_middleware(CORSMiddleware, allow_origins=extra, allow_origin_regex=_LOCAL_ORIGINS,
                       allow_methods=["*"], allow_headers=["*"], expose_headers=["X-GY-Mode"])

    @app.middleware("http")
    async def mark_mode(request: Request, call_next):
        resp = await call_next(request)
        resp.headers["X-GY-Mode"] = backend.mode  # 모든 응답에 현재 모드를 표시
        if backend.mode == "sample":
            resp.headers["X-GY-Sample-Warning"] = "SAMPLE MODE: canned samples, nothing is collected/translated/published"
        return resp

    # --- 오류 형식 통일 ----------------------------------------
    def err(status: int, kind: str, message: str, **extra_) -> JSONResponse:
        return JSONResponse(status_code=status, content={"error": {"kind": kind, "message": message, **extra_}})

    @app.exception_handler(NotFound)
    async def _nf(request, e):
        return err(404, "not_found", str(e))

    @app.exception_handler(RequestValidationError)
    async def _val(request, e):
        details = [{"field": ".".join(str(x) for x in d["loc"]), "problem": d["msg"]} for d in e.errors()]
        return err(422, "validation", "요청 값이 올바르지 않습니다: " + "; ".join(
            f"{d['field']} ({d['problem']})" for d in details), details=details)

    @app.exception_handler(StarletteHTTPException)
    async def _http(request, e):
        return err(e.status_code, "not_found" if e.status_code == 404 else "http", str(e.detail))

    async def _known(request, e):
        status, info = error_info(e)
        return err(status, info["kind"], info["message"])

    # 예상 가능한 오류는 종류별로 등록하고, 그 밖의 예기치 못한 오류는 마지막 줄의 Exception이 500으로 처리한다
    for exc_type in (ConfigError, CollectError, TranslateError, PublishError, GlossaryError, ValueError, Exception):
        app.add_exception_handler(exc_type, _known)

    # --- 상태 --------------------------------------------------
    @app.get("/health", tags=["상태"], summary="서버 상태와 모드")
    def health():
        """`mode`가 `sample`이면 샘플 응답을 돌려주는 중입니다."""
        try:
            g = svc.glossary.current()
        except GlossaryError as e:  # 용어표가 손상돼도 서버 상태는 볼 수 있어야 한다
            g = {"source_file": None, "entries": 0, "generated_at": None, "error": str(e)}
        return {"status": "ok", "mode": backend.mode,
                "warning": "샘플 모드: 실제 수집·번역·게시를 하지 않고 샘플을 돌려줍니다." if backend.mode == "sample" else None,
                "glossary": {"source_file": g["source_file"], "entries": g["entries"], "generated_at": g["generated_at"],
                             "error": g.get("error")},
                "keys": {"translate": bool(s.translate_key), "proofread": bool(s.proofread_key),
                         "wordpress": bool(s.wp_user and s.wp_app_password)},
                "providers": {"translate": s.translate_provider, "proofread": s.proofread_provider},
                "models": {"translate": s.translate_model_name, "proofread": s.proofread_model_name}}

    # --- 기사 --------------------------------------------------
    @app.get("/articles", tags=["기사"], summary="기간·게시판으로 기사 목록 조회")
    def list_articles(date_from: date = Query(alias="from", description="시작일 YYYY-MM-DD (KST, 포함)"),
                      date_to: date = Query(alias="to", description="종료일 YYYY-MM-DD (KST, 포함). 최대 31일"),
                      board: list[Board] | None = Query(None, description="news / people / research. 여러 개 가능, 생략하면 전체")):
        """서강대 홈페이지에서 기사를 찾아 최신순으로 돌려줍니다. 3개 게시판을 조회하므로 수 초 걸릴 수 있습니다.
        각 기사의 `status`는 처리 상태입니다(collected, detail_fetched, translated, proofread, approved, published, publish_failed).
        `translate_state`는 번역 작업 상태(queued, running, failed, 없으면 null)이고 실패하면 `translate_error`에 안내가 있습니다."""
        items = backend.search(date_from, date_to, board)
        return {"count": len(items), "articles": items}

    @app.get("/articles/{article_id}", tags=["기사"], summary="기사 한 건의 처리 상태")
    def get_article(article_id: str):
        return backend.article(article_id)

    @app.post("/articles/{article_id}/translate", tags=["번역"], status_code=202,
              summary="번역 시작 (수집 → 번역 → 교정)")
    def translate(article_id: str, force: bool = Query(False, description="저장된 번역·교정 결과를 쓰지 않고 처음부터 다시"),
                  skip_proofread: bool = Query(False, description="교정을 건너뜀 (교정용 키 없이 시험할 때)"),
                  redo_proofread: bool = Query(False, description="1차 번역은 그대로 두고 교정만 다시 (초안의 '교정 다시' 버튼)"),
                  x_sample_scenario: str | None = Header(None, description="샘플 모드 전용: fail")):
        """바로 작업 번호를 돌려줍니다. 진행 상태는 `GET /jobs/{job_id}`. 같은 기사의 번역이 이미 진행 중이면
        새로 시작하지 않고 그 작업을 돌려줍니다(`already_running: true`)."""
        job, started = backend.start_translate(article_id, force, skip_proofread, x_sample_scenario, redo_proofread)
        return {**job.public(), "already_running": not started}

    @app.get("/jobs/{job_id}", tags=["번역"], summary="작업 진행 상태")
    def get_job(job_id: str):
        """`status`: queued → running → succeeded | failed. `step`/`message`는 지금 하는 일(수집·번역·교정·초안 작성)입니다.
        실패하면 `error`에 `kind`와 담당자용 `message`가 있습니다."""
        job = backend.get_job(job_id)
        if not job:
            raise NotFound("작업을 찾을 수 없습니다. (서버를 다시 켜면 작업 기록은 사라집니다)")
        return job.public()

    @app.get("/articles/{article_id}/draft", tags=["번역"], response_model=Draft, summary="교정된 영문 초안")
    def get_draft(article_id: str):
        """담당자 검토용 초안입니다. `confirm_items`는 담당자가 확인해야 하는 명칭이고, 본문에서는
        `<mark data-confirm-id="c1">…</mark>`로 표시됩니다. `proofread`가 `failed`이면 교정 단계가 실패해 1차 번역만
        반영된 것이니 `notices`의 안내를 눈에 띄게 보여 주고 "교정 다시" 버튼(`POST /articles/{id}/translate?redo_proofread=true`)을 두세요."""
        return backend.draft(article_id)

    # --- 게시 --------------------------------------------------
    @app.post("/articles/{article_id}/publish", tags=["게시"], response_model=PublishResult,
              summary="승인본을 WordPress에 게시 (재시도도 같은 요청)")
    def publish(article_id: str, approved: ApprovedArticle,
                x_sample_scenario: str | None = Header(None, description="샘플 모드 전용: success / photo_only_fail / unknown")):
        """승인본(`ApprovedArticle`)을 보내면 사진을 올리고 글을 만든 뒤 결과를 돌려줍니다. 게시가 실패해도 HTTP 200이고
        `status`가 `failed`/`unknown`입니다(실패 단계 `failed_stage`, 원인 `error`). **재시도는 같은 요청을 다시 보내면 됩니다.**
        같은 `(article_id, version)`은 새 글을 만들지 않고, 수정본(`version` 증가)은 같은 글을 갱신합니다.
        확인 표시(`<mark data-confirm-id>`)가 남은 승인본은 게시하지 않습니다(`failed_stage: validate`)."""
        if approved.article_id != article_id:
            raise ValueError("주소의 기사 번호와 본문의 article_id가 다릅니다.")
        return backend.publish(approved, x_sample_scenario)

    @app.get("/articles/{article_id}/publish-result", tags=["게시"], response_model=PublishResult,
             summary="가장 최근 게시 결과")
    def publish_result(article_id: str, version: int | None = Query(None, description="생략하면 가장 최근")):
        return backend.last_publish(article_id, version)

    @app.post("/articles/{article_id}/republish", tags=["게시"], response_model=PublishResult,
              summary="서버에 저장된 승인본으로 다시 게시 (삭제·비공개된 글, 실패한 게시)")
    def republish(article_id: str):
        """번역·교정은 다시 하지 않습니다. 휴지통·비공개·임시글이면 그 글을 덮어써 다시 공개하고, 영구 삭제됐으면 새로 만듭니다.
        서버에 승인본이 없으면 404이고, 그때는 승인했던 브라우저가 `/publish`로 보냅니다."""
        return backend.republish(article_id)

    @app.get("/post-status", tags=["게시"], summary="게시한 글이 홈페이지에 남아 있는지 확인")
    def post_status(article_id: list[str] = Query(..., max_length=500, description="기사 번호 (여러 개)")):
        """`state`: published(공개 중) · missing(삭제·휴지통·비공개·임시글, `post_status`로 구분) · unknown(WordPress에 확인 불가).
        게시에 성공한 적이 없는 기사는 결과에 없습니다."""
        return {"statuses": backend.post_status(article_id)}

    # --- 진행상황 ----------------------------------------------
    @app.get("/progress", tags=["진행상황"], summary="번역을 시작한 모든 기사의 현재 상태 (날짜 제한 없음)")
    def progress():
        """`state`: queued · running · translate_failed · interrupted(서버 재시작으로 중단) · review(승인 대기) ·
        publish_failed · publish_unknown · published · missing(게시했지만 홈페이지에서 삭제·비공개됨). 확인 완료한 게시 기사는 빠집니다.
        게시 완료 기사는 WordPress에 남아 있는지 확인해 `post`(`/post-status`와 같은 형식)를 붙입니다. 확인 결과는 1분 동안 다시 씁니다."""
        items = backend.progress()
        return {"count": len(items), "articles": items}

    @app.post("/progress/{article_id}/acknowledge", tags=["진행상황"], summary="게시 완료 확인 (진행상황에서 숨김)")
    def acknowledge(article_id: str, body: Acknowledge):
        """화면에서 본 `publish_id`를 그대로 보냅니다. 그사이 다시 게시됐으면 거절합니다. 초안·게시 이력은 지우지 않습니다."""
        return backend.acknowledge(article_id, body.publish_id)

    # --- 정기 감시·집계 ----------------------------------------
    @app.get("/watch/status", tags=["정기 감시"], summary="감시 상태")
    def watch_status():
        return backend.watch_status()

    @app.get("/watch/new", tags=["정기 감시"], summary="감시가 새로 발견했고 아직 번역 대상으로 선택되지 않은 기사")
    def watch_new(limit: int = Query(50, ge=1, le=200),
                  today: bool = Query(False, description="한국 시각 기준 오늘 발견한 기사만")):
        """`has_unseen`: 담당자가 신규 기사 화면을 마지막으로 본 시각(`seen_at`, `POST /watch/seen`) 뒤에 발견한 기사가 있는지."""
        items = backend.watch_new(limit, today=today)
        seen_at = backend.watch_seen_at()
        return {"count": len(items), "articles": items, "seen_at": seen_at, "has_unseen": has_unseen(items, seen_at)}

    @app.post("/watch/seen", tags=["정기 감시"], summary="신규 기사 화면을 봤다고 기록 (플로팅 창의 NEW 배지를 지움)")
    def watch_seen():
        """웹앱이 신규 기사 화면(오늘 새로 발견한 기사)을 열 때 보냅니다. 이후에 새 기사가 발견되면 다시 `has_unseen`이 true가 됩니다."""
        return {"seen_at": backend.mark_watch_seen()}

    @app.post("/watch/run", tags=["정기 감시"], summary="지금 한 번 확인")
    def watch_run():
        return backend.watch_run()

    @app.get("/stats/today", tags=["정기 감시"], summary="플로팅 창용 집계 (KST 기준 오늘)")
    def stats_today():
        """`new_articles`: 감시가 발견했고 아직 번역 대상으로 선택되지 않은 기사 · `review_pending`: 현재 진행상황의 승인 대기와 같은 기준으로, 이전 날짜를 포함한
        검토 대기 초안 · `published_today`: 오늘 게시에 성공한 고유 기사 수 · `publish_failed`: 게시 실패 기사 수."""
        return backend.stats()

    # --- 용어표 ------------------------------------------------
    @app.get("/glossary", tags=["용어표"], summary="현재 용어표")
    def glossary():
        return backend.glossary_current()

    @app.post("/glossary/preview", tags=["용어표"], summary="새 직제기구표(.xlsx)의 변경 내역 미리보기")
    def glossary_preview(file: UploadFile = File(..., description="직제기구표 .xlsx 파일")):
        """파일을 올리면 용어표를 바꾸지 않고 추가·변경·삭제 내역과 영문명이 확정되지 않은 항목을 보여 줍니다.
        응답의 `upload_id`로 `POST /glossary/apply`를 호출하면 같은 파일이 적용됩니다."""
        return backend.glossary_preview(file.file.read(), file.filename or "직제기구표.xlsx")

    @app.post("/glossary/apply", tags=["용어표"], summary="미리본 직제기구표를 적용")
    def glossary_apply(body: dict):
        """본문: `{"upload_id": "...", "filename": "(선택)"}`. 이전 용어표는 자동 보관되고, 적용 직후의 번역부터 반영됩니다.
        이미 만든 초안은 바뀌지 않습니다."""
        return backend.glossary_apply(str(body.get("upload_id", "")), body.get("filename"))

    @app.get("/glossary/history", tags=["용어표"], summary="이전 용어표 이력")
    def glossary_history():
        return {"history": backend.glossary_history()}

    @app.post("/glossary/rollback", tags=["용어표"], summary="이전 용어표로 되돌리기")
    def glossary_rollback(body: dict):
        """본문: `{"history_id": "..."}`. 되돌리기 전 상태도 이력에 보관되어 다시 되돌릴 수 있습니다."""
        return backend.glossary_rollback(str(body.get("history_id", "")))

    # --- 인명 표기표 ------------------------------------------------
    @app.get("/people", tags=["인명 표기표"], summary="현재 인명 표기표")
    def current_people():
        return people.current()

    @app.post("/people/preview", tags=["인명 표기표"], summary="인명 표기표 전체 교체 내용 미리보기")
    def preview_people(file: UploadFile = File(..., description="인명 표기표 .xlsx 파일")):
        return people.preview(file.file.read(MAX_PEOPLE_UPLOAD + 1), file.filename or "인명 표기표.xlsx")

    @app.post("/people/apply", tags=["인명 표기표"], summary="미리 본 인명 표기표 적용")
    def apply_people(body: dict):
        return people.apply(str(body.get("upload_id", "")))

    # --- 담당자가 확인한 명칭 ------------------------------------
    @app.get("/confirmed-terms", tags=["확인된 명칭"], summary="담당자가 확인해 저장한 명칭 목록")
    def confirmed_list():
        """담당자가 영문명을 확인·확정한 명칭(외부 기관 포함)입니다. 다음 기사부터 용어표처럼 그대로 적용되어 다시 묻지 않습니다.
        직제기구표와 따로 보관되고, 직제기구표를 갱신해도 바뀌지 않습니다."""
        terms = backend.confirmed_list()
        return {"count": len(terms), "terms": terms}

    @app.post("/confirmed-terms", tags=["확인된 명칭"], summary="확인한 명칭을 저장 (같은 이름이면 영문명을 바꿈)")
    def confirmed_save(body: ConfirmedTermIn):
        """담당자가 확인 항목을 확정할 때 호출하세요(예: 한국법학교수회 → Korean Association of Law Professors).
        직제기구표에 공식 영문명이 있는 이름은 저장할 수 없습니다(422). 이미 있는 이름이면 새 영문명으로 바뀌고 `previous_en`을 돌려줍니다."""
        return backend.confirmed_save(body.term_ko, body.en, body.article_id, body.note)

    @app.delete("/confirmed-terms", tags=["확인된 명칭"], summary="저장된 명칭 지우기")
    def confirmed_delete(term_ko: str = Query(description="지울 한글 명칭")):
        return backend.confirmed_delete(term_ko)

    return app
