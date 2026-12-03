"""공통 데이터 모델 (초안).

DESIGN.md '공통 데이터와 처리 규칙'의 5개 접점을 옮긴 것이다.
LSJ와 contracts/ 합의가 끝나면 필드 이름·필수 여부·값이 없을 때의 표현을 맞춰 수정한다.
값이 없을 때는 일단 None(JSON null)로 통일한다.
"""
from datetime import date, datetime
from enum import Enum

from pydantic import BaseModel, Field


class Board(str, Enum):
    NEWS = "news"          # 서강 뉴스
    PEOPLE = "people"      # 서강 피플
    RESEARCH = "research"  # 연구 성과


class ArticleStatus(str, Enum):
    """기사 처리 상태 (이름·전환 조건은 LSJ와 합의 필요)."""
    COLLECTED = "collected"            # 목록에서 발견
    DETAIL_FETCHED = "detail_fetched"  # 본문·사진 수집 완료
    TRANSLATED = "translated"          # 1차 번역 완료
    PROOFREAD = "proofread"            # 교정 완료 = 검토 대기
    APPROVED = "approved"
    PUBLISHED = "published"
    PUBLISH_FAILED = "publish_failed"


# 1. 기사 목록·신규 감지
class ArticleSummary(BaseModel):
    article_id: str                 # 원문 기사 ID (중복 판정 기준)
    url: str
    board: Board
    published_date: date            # KST 기준 원문 게시일
    title_ko: str
    published_at: datetime | None = None  # 원문 게시 시각(KST). 정기 감시가 '이후 게시' 판정에 사용
    first_seen_at: datetime | None = None  # 정기 감시가 처음 발견한 시각


# 2. 교정 초안 → 담당자 웹앱
class Photo(BaseModel):
    photo_id: str
    source_url: str
    local_path: str | None = None
    position: int                   # 본문 내 순서
    caption_ko: str | None = None   # 캡션 없음 = None
    caption_en: str | None = None
    link: str | None = None         # 사진이 링크로 감싸져 있던 경우(예: 기부 배너)의 주소. 본문 figure의 data-link


class CollectedArticle(BaseModel):
    """collector가 상세 페이지에서 가져와 정제한 국문 기사."""
    article_id: str
    url: str
    board: Board
    title_ko: str
    published_at: datetime
    body_html: str                  # 정제된 HTML (합의사항 2-10~2-13)
    photos: list["Photo"] = Field(default_factory=list)
    thumbnail_url: str | None = None
    warnings: list[str] = Field(default_factory=list)  # 표·영상 변환 등 (로그·점검용)


class ConfirmItem(BaseModel):
    """담당자 확인이 필요한 명칭. AI가 임의로 확정하지 않는다.

    본문 영문에는 임시 번역을 <mark data-confirm-id="c1">…</mark>로 감싸 넣고, id로 이 항목과 연결한다.
    담당자가 확정하면 <mark>만 벗겨낸다.
    """
    id: str                         # "c1", "c2" ... 본문 mark와 연결
    term_ko: str
    reason: str                     # not_in_glossary | ambiguous | model_generated (화면 분기용 코드)
    candidates: list[str] = Field(default_factory=list)
    label: str = ""                 # 담당자에게 그대로 보여 줄 문장. 코드(reason)를 화면에 내지 않는다
    source_url: str | None = None   # 공식 영문명의 근거가 되는 주소(예: 서강대 캠퍼스 안내). 담당자가 눌러 확인한다
    official_en: str | None = None  # 직제기구표에 확정 영문명이 있는 이름이면 그 값 (초안을 내줄 때 채움, 저장 대상 아님)


class Draft(BaseModel):
    article_id: str
    title_ko: str
    title_en: str | None = None
    body_ko: str
    body_en: str | None = None      # 본문 형식(HTML/Markdown/블록)은 합의 후 확정
    photos: list[Photo] = Field(default_factory=list)
    confirm_items: list[ConfirmItem] = Field(default_factory=list)
    glossary_source: str | None = None  # 번역에 쓴 용어표 파일명
    proofread: str | None = None        # done(교정 반영) | failed(교정 실패, 1차 번역만 반영) | skipped(교정 안 함)
    notices: list[str] = Field(default_factory=list)  # 담당자에게 보일 안내(교정 실패 등). 있으면 화면에 눈에 띄게
    updated_at: datetime | None = None


# 3. 승인본 → WordPress
class ApprovedArticle(BaseModel):
    article_id: str
    version: int                    # 재시도 식별: (article_id, version)
    title: str
    body: str
    photos: list[Photo] = Field(default_factory=list)


# 4. WordPress → 웹앱
class PublishStatus(str, Enum):
    SUCCESS = "success"
    FAILED = "failed"
    UNKNOWN = "unknown"             # 글 생성 결과 불명


class PublishResult(BaseModel):
    article_id: str
    version: int
    status: PublishStatus
    post_id: int | None = None
    post_url: str | None = None
    media_ids: list[int] = Field(default_factory=list)  # 사진만 올라간 경우에도 채운다
    failed_stage: str | None = None  # media_upload | create_post | verify ...
    error: str | None = None
