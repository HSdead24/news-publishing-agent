"""샘플 모드의 데이터. contracts/ 의 샘플 JSON을 읽어 돌려준다.

⚠ 샘플 모드(API_MODE=sample)에서는 실제로 수집·번역·교정·게시를 하지 않는다. 담당자 웹앱 화면을 만들 때
쓰는 용도이며, 시연 영상·제출물에는 쓰지 않는다.
"""
import copy
import json
from datetime import date
from pathlib import Path

from common.config import BASE_DIR

CONTRACTS = BASE_DIR / "contracts"


def load(name: str) -> dict:
    data = json.loads((CONTRACTS / name).read_text(encoding="utf-8"))
    data.pop("_note", None)
    return data


def article_list() -> list[dict]:
    items = load("article_list.sample.json")["articles"]
    status = {"551975": "collected", "551959": "proofread", "551958": "published"}  # 화면에서 여러 상태를 볼 수 있게
    confirm = {"551959": 2, "551958": 0}  # 초안이 있는 기사만 값이 있다(551959의 초안은 확인 항목 2건짜리 샘플)
    return [{**a, "status": status.get(a["article_id"], "collected"), "confirm_count": confirm.get(a["article_id"])}
            for a in items]


def draft(article_id: str) -> dict:
    """551968은 확인 항목 없는 초안, 그 밖의 기사는 확인 항목(confirm_items)이 있는 초안을 돌려준다."""
    d = load("draft.sample.json") if article_id == "551968" else load("draft.confirm_example.json")
    d = copy.deepcopy(d)
    d["article_id"] = article_id
    return d


def publish_result(article_id: str, version: int, scenario: str) -> dict:
    name = {"success": "publish_result.success.json", "photo_only_fail": "publish_result.photo_only_fail.json",
            "unknown": "publish_result.unknown.json"}[scenario]
    r = load(name)
    r.update(article_id=article_id, version=version)
    return r


def glossary_preview() -> dict:
    return load("glossary_update.sample.json")


def stats(today: date) -> dict:
    return {"date": today.isoformat(), "new_articles": 2, "review_pending": 1, "needs_confirmation": 1,
            "confirm_items_total": 2, "published_today": 3, "publish_failed": 1}


SAMPLE_PUBLISH_SCENARIOS = ("success", "photo_only_fail", "unknown")
