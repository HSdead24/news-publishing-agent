"""설정 로딩. `.env`(없으면 환경변수)에서 읽는다.

키가 필요한 기능은 시작할 때 `require(...)`로 필요한 항목만 검사한다.
(수집만 실행하는데 번역 키가 없다고 막지 않기 위함)

번역·교정은 단계마다 서비스(PROVIDER)·키(API_KEY)·모델(MODEL)을 따로 정한다.
서비스는 anthropic | openai | gemini 중 사용자가 가진 키에 맞게 고르고, 모델을 비우면 서비스의 기본 모델을 쓴다.
"""
import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

def in_desktop_app() -> bool:
    """데스크톱 앱(electron/embedded.cjs)이 띄운 서버인지. 앱에는 .env가 없으므로 안내 문구를 '설정 화면' 기준으로 바꾼다."""
    return os.getenv("EDITORIAL_DESKTOP") == "1"


def evaluation_key_in_use(label: str) -> bool:
    """데스크톱 앱이 앱에 들어 있는 평가 전용 API 키로 이 서비스(오류 문구의 서비스 이름: OpenAI, Claude…)를 부르는지.
    앱은 담당자가 키를 넣지 않아 평가용 키를 쓰는 서비스 이름을 EDITORIAL_EVAL_KEYS에 쉼표로 넘긴다."""
    if not in_desktop_app():
        return False
    return label in {name.strip() for name in os.getenv("EDITORIAL_EVAL_KEYS", "").split(",") if name.strip()}


def where(env_text: str, app_text: str) -> str:
    """안내 문구 중 설정 위치 부분: 개발 실행은 .env 기준, 데스크톱 앱은 설정 화면 기준."""
    return app_text if in_desktop_app() else env_text


# 데스크톱 앱에서 누락 항목을 보여 줄 때 쓰는 이름과 안내
APP_HINTS = {
    "TRANSLATE_API_KEY": ("1차 번역 API 키", "메뉴의 설정에서 1차 번역의 API 키를 입력하세요."),
    "PROOFREAD_API_KEY": ("2차 검증 API 키", "메뉴의 설정에서 2차 검증·교정의 API 키를 입력하세요."),
    "WP_BASE_URL": ("WordPress 주소", "메뉴의 설정에서 WordPress 주소를 입력하세요."),
    "WP_USER": ("WordPress 게시용 계정", "메뉴의 설정에서 WordPress 게시용 계정을 입력하세요."),
    "WP_APP_PASSWORD": ("WordPress 애플리케이션 비밀번호", "메뉴의 설정에서 애플리케이션 비밀번호를 입력하세요."),
}

# 항목 → 안내 문구 (누락 시 담당자에게 그대로 보여 줄 수 있는 설명)
HINTS = {
    "TRANSLATE_API_KEY": "1차 번역에 쓸 API 키입니다. TRANSLATE_PROVIDER에 고른 서비스의 키를 .env의 TRANSLATE_API_KEY에 입력하세요.",
    "PROOFREAD_API_KEY": "2차 검증·교정에 쓸 API 키입니다. PROOFREAD_PROVIDER에 고른 서비스의 키를 .env의 PROOFREAD_API_KEY에 입력하세요.",
    "WP_BASE_URL": "WordPress 주소입니다. 예: http://localhost:8080",
    "WP_USER": "WordPress 게시용 계정 이름입니다.",
    "WP_APP_PASSWORD": "WordPress 애플리케이션 비밀번호입니다. (사용자 > 프로필 > 애플리케이션 비밀번호)",
}


# 번역·교정에 쓸 수 있는 서비스와 모델을 비워 두었을 때 쓰는 기본 모델 (.env.example의 권장 모델과 같게 유지)
DEFAULT_MODELS = {
    "anthropic": "claude-sonnet-5-5",
    "openai": "gpt-6-luna",
    "gemini": "gemini-3.8-flash",
}
PROVIDERS = tuple(DEFAULT_MODELS)


class ConfigError(RuntimeError):
    """필수 설정이 없을 때."""


@dataclass(frozen=True)
class Settings:
    wp_base_url: str
    wp_user: str
    wp_app_password: str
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
    # 1차 번역·2차 검증 각각의 서비스(anthropic | openai | gemini), 키, 모델(비우면 서비스 기본 모델)
    translate_provider: str = "openai"
    translate_api_key: str = ""
    translate_model: str = ""
    proofread_provider: str = "anthropic"
    proofread_api_key: str = ""
    proofread_model: str = ""

    @property
    def translate_key(self) -> str:
        return self.translate_api_key.strip()

    @property
    def proofread_key(self) -> str:
        return self.proofread_api_key.strip()

    @property
    def translate_model_name(self) -> str:
        return self.translate_model.strip() or DEFAULT_MODELS.get(self.translate_provider, "")

    @property
    def proofread_model_name(self) -> str:
        return self.proofread_model.strip() or DEFAULT_MODELS.get(self.proofread_provider, "")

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
        wp_base_url=os.getenv("WP_BASE_URL", "http://localhost:8080").rstrip("/"),
        wp_user=os.getenv("WP_USER", ""),
        wp_app_password=os.getenv("WP_APP_PASSWORD", ""),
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
        translate_provider=(os.getenv("TRANSLATE_PROVIDER") or Settings.translate_provider).strip().lower(),
        translate_api_key=os.getenv("TRANSLATE_API_KEY", ""),
        translate_model=os.getenv("TRANSLATE_MODEL", ""),
        proofread_provider=(os.getenv("PROOFREAD_PROVIDER") or Settings.proofread_provider).strip().lower(),
        proofread_api_key=os.getenv("PROOFREAD_API_KEY", ""),
        proofread_model=os.getenv("PROOFREAD_MODEL", ""),
    )


_ENV_FIELDS = {
    "TRANSLATE_API_KEY": "translate_key",
    "PROOFREAD_API_KEY": "proofread_key",
    "WP_BASE_URL": "wp_base_url",
    "WP_USER": "wp_user",
    "WP_APP_PASSWORD": "wp_app_password",
}


def require(*names: str, settings: Settings | None = None) -> Settings:
    """지정한 환경변수가 모두 채워져 있는지 확인한다. 없으면 ConfigError."""
    s = settings or get_settings()
    missing = [n for n in names if not getattr(s, _ENV_FIELDS[n])]
    if missing:
        if in_desktop_app():
            lines = [f"- {APP_HINTS[n][0]}: {APP_HINTS[n][1]}" if n in APP_HINTS else f"- {n}" for n in missing]
        else:
            lines = [f"- {n}: {HINTS.get(n, '값이 필요합니다.')}" for n in missing]
        raise ConfigError("필수 설정이 비어 있습니다.\n" + "\n".join(lines))
    return s
