"""설정 로딩. `.env`(없으면 환경변수)에서 읽는다.

키가 필요한 기능은 시작할 때 `require(...)`로 필요한 항목만 검사한다.
(수집만 실행하는데 OpenAI 키가 없다고 막지 않기 위함)
"""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

# 항목 → 안내 문구 (누락 시 담당자에게 그대로 보여 줄 수 있는 설명)
HINTS = {
    "TRANSLATE_API_KEY": "TRANSLATE_PROVIDER에 해당하는 API 키를 .env에 입력하세요.",
    "PROOFREAD_API_KEY": "PROOFREAD_PROVIDER에 해당하는 API 키를 .env에 입력하세요.",
    "ANTHROPIC_API_KEY": "Claude API 키입니다. .env의 ANTHROPIC_API_KEY에 입력하세요.",
    "OPENAI_API_KEY": "OpenAI(ChatGPT) API 키입니다. .env의 OPENAI_API_KEY에 입력하세요.",
    "GEMINI_API_KEY": "Google Gemini API 키입니다. .env의 GEMINI_API_KEY에 입력하세요. (Google AI Studio에서 발급)",
    "GEMINI_MODEL": "사용할 Gemini 모델 이름입니다. .env의 GEMINI_MODEL에 입력하세요. 예: gemini-2.5-flash",
    "WP_BASE_URL": "WordPress 주소입니다. 예: http://localhost:8080",
    "WP_USER": "WordPress 게시용 계정 이름입니다.",
    "WP_APP_PASSWORD": "WordPress 애플리케이션 비밀번호입니다. (사용자 > 프로필 > 애플리케이션 비밀번호)",
}


class ConfigError(RuntimeError):
    """필수 설정이 없을 때."""


@dataclass(frozen=True)
class Settings:
    anthropic_api_key: str
    openai_api_key: str
    wp_base_url: str
    wp_user: str
    wp_app_password: str
    claude_model: str
    openai_model: str
    data_dir: Path
    log_dir: Path
    request_timeout: float
    watch_interval_sec: int
    # 서강대 서버 호출 방식. 막히면 .env의 HTTP_USER_AGENT로 바꿀 수 있다.
    http_user_agent: str = "SogangNewsAgent/0.1 (university contest project)"
    request_interval: float = 0.5  # 요청 사이 최소 간격(초)
    # API 서버: live(실제 동작) | sample(번역·게시 없이 contracts/ 샘플을 돌려줌: 화면 개발용)
    api_mode: str = "live"
    watch_enabled: bool = True     # API 서버가 신규 기사 정기 감시를 같이 돌릴지
    api_cors_origins: str = ""     # 쉼표로 구분한 추가 허용 주소. 비우면 localhost와 Electron(file://)만
    sample_step_seconds: float = 1.0  # 샘플 모드에서 각 단계가 걸리는 것처럼 보이는 시간(초)
    # 번역·교정에 쓸 서비스. 번역: anthropic | gemini, 교정: openai | gemini (gemini는 무료 키로 시험할 때)
    translate_provider: str = "anthropic"
    proofread_provider: str = "openai"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-2.5-flash"
    translate_api_key: str = ""
    proofread_api_key: str = ""

    @property
    def translate_key(self) -> str:
        fallback = {"anthropic": self.anthropic_api_key, "gemini": self.gemini_api_key}
        return self.translate_api_key.strip() or fallback.get(self.translate_provider, "")

    @property
    def proofread_key(self) -> str:
        fallback = {"openai": self.openai_api_key, "gemini": self.gemini_api_key}
        return self.proofread_api_key.strip() or fallback.get(self.proofread_provider, "")

    @property
    def db_path(self) -> Path:
        return self.data_dir / "app.db"

    @property
    def image_dir(self) -> Path:
        return self.data_dir / "images"


def _path(name: str, default: str) -> Path:
    p = Path(os.getenv(name, default))
    return p if p.is_absolute() else BASE_DIR / p


def _num(name: str, default, cast):
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return cast(raw)
    except ValueError:
        raise ConfigError(f"{name} 값이 숫자가 아닙니다: {raw!r}. .env에서 숫자로 고쳐 주세요. (예: {name}={default})") from None


def get_settings() -> Settings:
    s = _build_settings()
    if s.watch_interval_sec < 60:
        raise ConfigError(f"WATCH_INTERVAL_SEC는 60초 이상이어야 합니다. (서강대 서버에 부담을 주지 않기 위함, 현재 {s.watch_interval_sec})")
    return s


def _build_settings() -> Settings:
    return Settings(
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", ""),
        openai_api_key=os.getenv("OPENAI_API_KEY", ""),
        wp_base_url=os.getenv("WP_BASE_URL", "http://localhost:8080").rstrip("/"),
        wp_user=os.getenv("WP_USER", ""),
        wp_app_password=os.getenv("WP_APP_PASSWORD", ""),
        # Claude는 Sonnet 5.5로 확정(2026-12-03). OpenAI 모델은 키 발급 뒤 .env의 OPENAI_MODEL에 입력.
        claude_model=os.getenv("CLAUDE_MODEL") or "claude-sonnet-5-5",
        openai_model=os.getenv("OPENAI_MODEL", ""),
        data_dir=_path("DATA_DIR", "data"),
        log_dir=_path("LOG_DIR", "logs"),
        request_timeout=_num("REQUEST_TIMEOUT", 30.0, float),
        watch_interval_sec=_num("WATCH_INTERVAL_SEC", 600, int),
        http_user_agent=os.getenv("HTTP_USER_AGENT") or Settings.http_user_agent,
        request_interval=_num("REQUEST_INTERVAL", 0.5, float),
        api_mode=(os.getenv("API_MODE") or "live").strip().lower(),
        watch_enabled=(os.getenv("WATCH_ENABLED") or "true").strip().lower() in ("1", "true", "yes", "on"),
        api_cors_origins=os.getenv("API_CORS_ORIGINS", ""),
        sample_step_seconds=_num("SAMPLE_STEP_SECONDS", 1.0, float),
        translate_provider=(os.getenv("TRANSLATE_PROVIDER") or "anthropic").strip().lower(),
        proofread_provider=(os.getenv("PROOFREAD_PROVIDER") or "openai").strip().lower(),
        gemini_api_key=os.getenv("GEMINI_API_KEY", ""),
        gemini_model=os.getenv("GEMINI_MODEL") or "gemini-2.5-flash",
        translate_api_key=os.getenv("TRANSLATE_API_KEY", ""),
        proofread_api_key=os.getenv("PROOFREAD_API_KEY", ""),
    )


_ENV_FIELDS = {
    "TRANSLATE_API_KEY": "translate_key",
    "PROOFREAD_API_KEY": "proofread_key",
    "ANTHROPIC_API_KEY": "anthropic_api_key",
    "OPENAI_API_KEY": "openai_api_key",
    "GEMINI_API_KEY": "gemini_api_key",
    "GEMINI_MODEL": "gemini_model",
    "WP_BASE_URL": "wp_base_url",
    "WP_USER": "wp_user",
    "WP_APP_PASSWORD": "wp_app_password",
    "CLAUDE_MODEL": "claude_model",
    "OPENAI_MODEL": "openai_model",
}


def require(*names: str, settings: Settings | None = None) -> Settings:
    """지정한 환경변수가 모두 채워져 있는지 확인한다. 없으면 ConfigError."""
    s = settings or get_settings()
    missing = [n for n in names if not getattr(s, _ENV_FIELDS[n])]
    if missing:
        lines = [f"- {n}: {HINTS.get(n, '값이 필요합니다.')}" for n in missing]
        raise ConfigError("필수 설정이 비어 있습니다.\n" + "\n".join(lines))
    return s
