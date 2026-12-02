"""오류를 항상 같은 모양으로 돌려준다: {"error": {"kind": "...", "message": "..."}}

message는 담당자에게 그대로 보여 줄 수 있는 설명이고, kind는 화면이 분기할 때 쓰는 코드이다.
"""
from collector.client import CollectError
from common.config import ConfigError
from common.logging import get_logger
from glossary.build import GlossaryError
from publisher.client import PublishError
from translation.base import TranslateError

log = get_logger("api")


def error_info(e: Exception) -> tuple[int, dict]:
    """예외 → (HTTP 상태 코드, {"kind", "message"})"""
    if isinstance(e, ConfigError):
        return 503, {"kind": "config", "message": str(e)}
    if isinstance(e, CollectError):
        return (404 if e.kind == "not_found" else 502), {"kind": f"collect_{e.kind}", "message": str(e)}
    if isinstance(e, TranslateError):
        return (503 if e.kind in ("setup", "auth", "model") else 502), {"kind": f"translate_{e.kind}", "message": str(e)}
    if isinstance(e, PublishError):
        return 502, {"kind": f"publish_{e.kind}", "message": str(e)}
    if isinstance(e, GlossaryError):
        return 422, {"kind": "glossary", "message": str(e)}
    if isinstance(e, ValueError):
        return 422, {"kind": "validation", "message": str(e)}
    log.exception("예기치 못한 오류")
    return 500, {"kind": "internal", "message": f"예기치 못한 오류가 발생했습니다. 로그(logs/app.log)를 확인하세요. ({type(e).__name__})"}
