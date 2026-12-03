"""승인본 게시.

흐름: 승인본 검사 → WordPress 연결 확인 → 사진 올리기(이미 올린 것은 재사용) → 글 만들기/갱신 → 결과 확인.

- 같은 기사는 슬러그(`sogang-{기사ID}`)로 한 글만 유지한다. 재시도·재게시는 새 글이 아니라 같은 글을 찾아 쓴다.
- 결과는 success / failed / unknown. 글 생성 요청의 응답을 못 받으면 슬러그로 글이 있는지 조회해
  있으면 복구(success), 없다고 확인되면 failed(안전하게 재시도 가능), 조회도 못 하면 unknown으로 돌려준다.
- 사진만 올라가고 글이 실패한 경우에도 올라간 사진의 media_ids를 돌려주고, 재시도 때 다시 올리지 않는다.
"""
import hashlib
import mimetypes
import threading
from pathlib import Path

from collector.images import resolve_local
from common.config import Settings, get_settings
from common.logging import get_logger
from common.models import ApprovedArticle, ArticleStatus, PublishResult, PublishStatus
from common.store import Store

from .client import PublishError, WordPressClient
from .render import MediaRef, caption_text, parse_marker, plain_title, render_content

log = get_logger("publisher")

CATEGORY = {"news": "Sogang News", "people": "Sogang People", "research": "Research"}
MEDIA_STAGE = "publish_media"
IMAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".gif", ".webp"}


# 같은 기사를 동시에 게시하면(더블클릭 등) 둘 다 "글 없음"으로 보고 글을 두 번 만들 수 있다.
# API는 요청마다 Publisher를 새로 만들므로, 기사별 잠금은 모든 Publisher가 공유한다. (서버 프로세스가 하나일 때 유효)
_LOCKS: dict[str, threading.Lock] = {}
_LOCKS_GUARD = threading.Lock()


def _article_lock(article_id: str) -> threading.Lock:
    with _LOCKS_GUARD:
        return _LOCKS.setdefault(article_id, threading.Lock())


def post_slug(article_id: str) -> str:
    return f"sogang-{article_id}"


class Publisher:
    def __init__(self, client: WordPressClient | None = None, store: Store | None = None,
                 settings: Settings | None = None):
        self.settings = settings or get_settings()
        self.client = client or WordPressClient.from_settings(self.settings)
        self.store = store or Store(self.settings.db_path)

    # --- 게시 --------------------------------------------------
    def publish(self, approved: ApprovedArticle) -> PublishResult:
        aid, ver = approved.article_id, approved.version
        uploaded: dict[str, MediaRef] = {}
        try:
            with _article_lock(aid):  # 같은 기사는 한 번에 하나만 처리한다
                result = self._publish(approved, uploaded)
        except PublishError as e:
            stage = getattr(e, "stage", None) or "publish"
            result = PublishResult(article_id=aid, version=ver, status=PublishStatus.FAILED, failed_stage=stage,
                                   media_ids=[m.id for m in uploaded.values()], error=str(e))
        self._record(result)
        return result

    def _publish(self, approved: ApprovedArticle, uploaded: dict[str, MediaRef]) -> PublishResult:
        aid, ver = approved.article_id, approved.version
        title = self._stage("validate", lambda: plain_title(approved.title))
        if not title or not approved.body.strip():
            raise _tag("validate", PublishError("not_approved", "제목 또는 본문이 비어 있어 게시할 수 없습니다."))
        # 확인 표시가 남았는지, 본문의 사진이 모두 승인본에 있는지 올리기 전에 검사한다
        self._stage("validate", lambda: render_content(
            aid, ver, approved.body, {p.photo_id: MediaRef(0, "x") for p in approved.photos}))

        # 더 최신 승인본이 이미 게시되어 있으면, 옛 승인본으로 되돌리지 않고 거부한다
        newest = self.store.latest_success_version(aid)
        if newest is not None and newest > ver:
            raise _tag("validate", PublishError(
                "not_approved", f"이미 더 최신 승인본(v{newest})이 게시되어 있어 v{ver}은 게시할 수 없습니다. 최신 승인본을 다시 보내세요."))

        # 이미 같은 승인본이 게시되어 있으면 그대로 돌려준다 (중복 방지)
        prior = self.store.last_publish(aid, ver)
        if prior and prior["status"] == PublishStatus.SUCCESS.value:
            post = self._safe(lambda: self.client.get_post(prior["payload"]["post_id"]))
            if post and post.get("status") == "publish" and post.get("slug") == post_slug(aid):
                log.info("이미 게시된 승인본입니다: %s v%s", aid, ver)
                return PublishResult.model_validate(prior["payload"])

        self._stage("connect", self.client.check)
        media = self._upload_photos(approved, uploaded)
        content = render_content(aid, ver, approved.body, media)
        payload = {"title": title, "content": content, "status": "publish", "slug": post_slug(aid),
                   "categories": [self._category(aid)]}
        if media:
            payload["featured_media"] = next(iter(media.values())).id
        media_ids = [m.id for m in media.values()]

        existing = self._stage("find_post", lambda: self.client.find_post(post_slug(aid))
                               or self._previous_post(aid))
        try:
            post = (self.client.update_post(existing["id"], payload) if existing else self.client.create_post(payload))
        except PublishError as e:
            if not e.ambiguous:
                raise _tag("create_post", e)
            return self._recover(aid, ver, media_ids, e)
        return self._success(aid, ver, post, media_ids)

    def _previous_post(self, aid: str) -> dict | None:
        """슬러그로 못 찾은 글 중 전에 게시한 이 기사의 글. 휴지통에 있으면 슬러그가 바뀌므로 번호로 찾는다.
        이 글을 갱신해야 나중에 휴지통에서 복원해 같은 기사가 두 개가 되는 일이 없다."""
        prior = self.store.latest_success(aid)
        post = self.client.get_post(prior["post_id"]) if prior and prior.get("post_id") else None
        marker = parse_marker((post or {}).get("content", {}).get("raw", ""))
        return post if marker and marker[0] == aid else None  # 번호가 다른 글에 다시 쓰였으면 건드리지 않는다

    # --- 게시 상태 확인 ------------------------------------------
    def post_statuses(self, post_ids: dict[str, int]) -> dict[str, dict]:
        """{기사 번호: 글 번호} → {기사 번호: {"state": published|missing|unknown, "post_status"}}.
        post_status는 WordPress의 상태(trash, private, draft …)이고 글이 없으면 None.
        확인하지 못한 것(연결·로그인 실패, 시간 초과)은 삭제로 보지 않고 unknown으로 둔다."""
        out: dict[str, dict] = {}
        pairs = list(post_ids.items())
        for start in range(0, len(pairs), 100):
            chunk = pairs[start:start + 100]
            try:
                posts = {p["id"]: p for p in self.client.list_posts([post_id for _, post_id in chunk])}
            except PublishError as e:
                log.warning("게시 상태를 확인하지 못했습니다: %s", e)
                out.update({aid: {"state": "unknown", "post_status": None} for aid, _ in chunk})
                continue
            for aid, post_id in chunk:
                post = posts.get(post_id)
                # 글 번호만 같고 다른 글일 수 있어(WordPress 초기화 등) 슬러그도 대조한다
                if not post or post.get("slug") not in (post_slug(aid), f"{post_slug(aid)}__trashed"):
                    out[aid] = {"state": "missing", "post_status": None}
                else:
                    out[aid] = {"state": "published" if post.get("status") == "publish" else "missing",
                                "post_status": post.get("status")}
        return out

    def _recover(self, aid: str, ver: int, media_ids: list[int], cause: PublishError) -> PublishResult:
        """글 생성 요청의 응답을 받지 못했을 때: WordPress에 글이 만들어졌는지 확인해 복구한다."""
        try:
            post = self.client.find_post(post_slug(aid))
        except PublishError as e:
            return PublishResult(article_id=aid, version=ver, status=PublishStatus.UNKNOWN, media_ids=media_ids,
                                 failed_stage="create_post",
                                 error=f"글이 만들어졌는지 확인하지 못했습니다. WordPress 상태를 확인한 뒤 재시도하세요. ({cause})")
        found = parse_marker((post or {}).get("content", {}).get("raw", ""))
        if post and found == (aid, ver) and post.get("status") == "publish":
            log.warning("응답은 못 받았지만 글이 만들어져 있어 복구했습니다: %s", post["id"])
            return self._success(aid, ver, post, media_ids)
        return PublishResult(article_id=aid, version=ver, status=PublishStatus.FAILED, media_ids=media_ids,
                             failed_stage="create_post",
                             error=f"글 생성 응답을 받지 못했고, WordPress에서 글이 확인되지 않았습니다. 재시도할 수 있습니다. ({cause})")

    @staticmethod
    def _success(aid: str, ver: int, post: dict, media_ids: list[int]) -> PublishResult:
        return PublishResult(article_id=aid, version=ver, status=PublishStatus.SUCCESS, post_id=post["id"],
                             post_url=post.get("link"), media_ids=media_ids)

    # --- 사진 --------------------------------------------------
    def _upload_photos(self, approved: ApprovedArticle, uploaded: dict[str, MediaRef]) -> dict[str, MediaRef]:
        aid = approved.article_id
        cache = self.store.get_stage(aid, MEDIA_STAGE) or {}
        refs: dict[str, MediaRef] = {}
        for p in sorted(approved.photos, key=lambda x: x.position):
            try:
                path = resolve_local(p.local_path) if p.local_path else None
                if not path or not path.exists():
                    raise PublishError("file", f"사진 파일이 없습니다({p.photo_id}). 기사를 다시 가져오세요.")
                # 요청 본문의 경로를 그대로 믿으면 서버 PC의 아무 파일이나 WordPress에 올릴 수 있다 → data 폴더 안의 이미지만 허용
                if not path.resolve().is_relative_to(self.settings.data_dir.resolve()):
                    raise PublishError("file", f"허용되지 않은 사진 경로입니다({p.photo_id}). 서버가 내려받은 사진(data/images/…)만 올릴 수 있습니다.")
                if path.suffix.lower() not in IMAGE_SUFFIXES:
                    raise PublishError("file", f"이미지 파일이 아닙니다({p.photo_id}, {path.suffix or '확장자 없음'}).")
                data = path.read_bytes()
                digest = hashlib.sha256(data).hexdigest()
                hit = cache.get(p.photo_id)
                ref = None
                if hit and hit.get("sha256") == digest and self.client.get_media(hit["id"]):
                    ref = MediaRef(hit["id"], hit["url"])  # 이미 올린 사진 재사용
                else:
                    slug = f"sogang-{aid}-{p.photo_id}"
                    found = None if hit else self.client.find_media(slug)  # 저장소를 잃었어도 같은 사진을 다시 올리지 않는다
                    if found:
                        ref = MediaRef(found["id"], found["source_url"])
                    else:
                        mime = mimetypes.guess_type(path.name)[0] or "image/jpeg"
                        m = self.client.upload_media(data, f"{slug}{path.suffix.lower()}", mime,
                                                     alt_text=p.caption_en or "", caption=p.caption_en or "")
                        ref = MediaRef(m["id"], m["source_url"])
                refs[p.photo_id] = uploaded[p.photo_id] = ref
                cache[p.photo_id] = {"id": ref.id, "url": ref.url, "sha256": digest}
                self.store.save_stage(aid, MEDIA_STAGE, cache)
            except PublishError as e:
                raise _tag("media_upload", e)
        return refs

    def _category(self, aid: str) -> int:
        row = self.store.get_article(aid)
        board = row["board"] if row else "news"
        try:
            return self.client.category_id(board, CATEGORY.get(board, board))
        except PublishError as e:
            raise _tag("category", e)

    # --- 보조 --------------------------------------------------
    def _stage(self, name: str, fn):
        try:
            return fn()
        except PublishError as e:
            raise _tag(name, e)

    @staticmethod
    def _safe(fn):
        try:
            return fn()
        except PublishError:
            return None

    def _record(self, r: PublishResult) -> None:
        self.store.log_publish(r.article_id, r.version, r.status.value, r.model_dump(mode="json"))
        if self.store.get_article(r.article_id):
            self.store.set_status(r.article_id, ArticleStatus.PUBLISHED.value if r.status is PublishStatus.SUCCESS
                                  else ArticleStatus.PUBLISH_FAILED.value)
        if r.status is not PublishStatus.SUCCESS:
            log.error("게시 %s [%s]: %s", r.status.value, r.failed_stage, r.error)

    # --- 결과 대조 ---------------------------------------------
    def verify(self, approved: ApprovedArticle, result: PublishResult) -> list[str]:
        """게시된 글을 읽어 승인본과 제목·사진 수·캡션을 대조한다. 다른 점이 없으면 빈 목록."""
        from bs4 import BeautifulSoup

        post = self.client.get_post(result.post_id)
        if not post:
            return ["WordPress에서 글을 찾을 수 없습니다."]
        diffs = []
        if BeautifulSoup(post["title"]["raw"], "html.parser").get_text().strip() != plain_title(approved.title):
            diffs.append("제목이 다릅니다.")
        want = BeautifulSoup(approved.body, "html.parser")
        got = BeautifulSoup(post["content"]["raw"], "html.parser")
        if len(want.find_all("figure")) != len(got.find_all("img")):
            diffs.append(f"사진 수가 다릅니다. (승인본 {len(want.find_all('figure'))}, 게시글 {len(got.find_all('img'))})")
        want_caps = [caption_text(c.get_text()) for c in want.find_all("figcaption")]
        got_caps = [caption_text(c.get_text()) for c in got.find_all("figcaption")]
        if want_caps != got_caps:
            diffs.append("사진 캡션이 다릅니다.")
        w_paras = [p.get_text().strip() for p in want.find_all(["p", "h2", "h3", "h4"]) if p.get_text().strip()]
        g_paras = [p.get_text().strip() for p in got.find_all(["p", "h2", "h3", "h4"]) if p.get_text().strip()]
        if w_paras != g_paras:
            diffs.append("본문 문단이 다릅니다.")
        return diffs


def _tag(name: str, e: PublishError) -> PublishError:
    e.stage = name  # type: ignore[attr-defined]
    return e
