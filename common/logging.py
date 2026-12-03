"""콘솔 + 파일(logs/app.log, 순환) 로깅. API 키·비밀번호는 자동으로 가린다."""
import logging
import os
import re
from logging.handlers import RotatingFileHandler

from .config import get_settings

SECRET_ENV_NAMES = ("TRANSLATE_API_KEY", "PROOFREAD_API_KEY", "ANTHROPIC_API_KEY",
                    "OPENAI_API_KEY", "GEMINI_API_KEY", "WP_APP_PASSWORD")
# 환경변수에 없어도 키처럼 보이는 문자열은 가린다
KEY_PATTERN = re.compile(r"\b(sk-[A-Za-z0-9_\-]{8,}|AIza[A-Za-z0-9_\-]{10,}|Bearer\s+[A-Za-z0-9._\-]{8,})")
FORMAT = "%(asctime)s %(levelname)-7s [%(name)s] %(message)s"


class MaskSecrets(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        msg = record.getMessage()
        for name in SECRET_ENV_NAMES:
            value = os.getenv(name, "")
            if len(value) >= 6:
                msg = msg.replace(value, "***")
        msg = KEY_PATTERN.sub("***", msg)
        record.msg, record.args = msg, ()
        return True


_configured = False


def setup_logging(level: int = logging.INFO) -> None:
    """프로그램 시작점에서 한 번 호출한다. 여러 번 불러도 핸들러는 한 번만 붙는다."""
    global _configured
    if _configured:
        return
    s = get_settings()
    s.log_dir.mkdir(parents=True, exist_ok=True)
    root = logging.getLogger()
    root.setLevel(level)
    mask = MaskSecrets()
    handlers = [
        logging.StreamHandler(),
        RotatingFileHandler(s.log_dir / "app.log", maxBytes=2_000_000, backupCount=3, encoding="utf-8"),
    ]
    for h in handlers:
        h.setFormatter(logging.Formatter(FORMAT))
        h.addFilter(mask)
        root.addHandler(h)
    # 라이브러리가 요청 URL/헤더를 과하게 남기지 않게 한다
    logging.getLogger("httpx").setLevel(logging.WARNING)
    _configured = True


def get_logger(name: str) -> logging.Logger:
    """예: get_logger("collector"), get_logger("translation")"""
    return logging.getLogger(name)
