"""기사 사진을 data/images/{기사ID}/pN.확장자 로 내려받는다. 이미 받은 파일은 건너뛰어 재시도가 빠르다."""
from pathlib import Path
from urllib.parse import urlparse

from common.config import BASE_DIR, Settings, get_settings
from common.logging import get_logger
from common.models import Photo

from .client import SogangClient

log = get_logger("collector.images")

_EXT_BY_TYPE = {"image/jpeg": ".jpg", "image/png": ".png", "image/gif": ".gif", "image/webp": ".webp"}
_KNOWN_EXT = {".jpg", ".jpeg", ".png", ".gif", ".webp"}


def resolve_local(local_path: str) -> Path:
    """Photo.local_path(프로젝트 기준 상대경로 또는 절대경로) → 실제 경로."""
    p = Path(local_path)
    return p if p.is_absolute() else BASE_DIR / p


def _rel(path: Path) -> str:
    try:
        return path.resolve().relative_to(BASE_DIR.resolve()).as_posix()
    except ValueError:
        return str(path)


def _ext(url: str, content_type: str) -> str:
    suffix = Path(urlparse(url).path).suffix.lower()
    return suffix if suffix in _KNOWN_EXT else _EXT_BY_TYPE.get(content_type, ".jpg")


def download_photos(client: SogangClient, article_id: str, photos: list[Photo],
                    settings: Settings | None = None) -> None:
    """photos 각 항목의 local_path를 채운다. 실패하면 CollectError (이미 받은 사진은 남는다)."""
    s = settings or get_settings()
    dest = s.image_dir / article_id
    dest.mkdir(parents=True, exist_ok=True)
    for p in photos:
        done = [f for f in dest.glob(f"{p.photo_id}.*") if f.suffix != ".part" and f.stat().st_size > 0]
        if done:
            p.local_path = _rel(done[0])
            continue
        content, ctype = client.download(p.source_url)
        path = dest / f"{p.photo_id}{_ext(p.source_url, ctype)}"
        tmp = path.with_name(path.name + ".part")
        tmp.write_bytes(content)
        tmp.replace(path)  # 다 받은 뒤에만 이름을 바꿔 깨진 파일이 남지 않게 한다
        p.local_path = _rel(path)
        log.info("사진 저장: %s (%d bytes)", path.name, len(content))
