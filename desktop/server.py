"""데스크톱 앱(Electron)이 실행하는 서버 시작점. PyInstaller로 묶어 Python 없이 실행된다.

설정은 앱이 환경변수로 넘긴다: API_MODE, API_PORT, DATA_DIR, LOG_DIR, GLOSSARY_DIR, 번역·검증·WordPress 항목.
개발 중 확인:  API_PORT=18765 .venv/bin/python -m desktop.server
"""
import os
import sys


def main() -> None:
    # Windows에서 출력이 파이프로 연결되면 한글·기호가 깨지거나 오류가 나지 않도록 UTF-8로 맞춘다
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")

    import uvicorn

    from common.config import ConfigError, get_settings

    try:
        get_settings()
    except ConfigError as e:
        print(f"설정 오류: {e}", file=sys.stderr)
        sys.exit(2)

    from api.main import create_app

    # 문자열("api.main:create_app") 대신 객체를 넘겨야 PyInstaller가 모듈을 빠뜨리지 않는다
    uvicorn.run(create_app(), host="127.0.0.1", port=int(os.environ.get("API_PORT", "18765")), log_level="info")


if __name__ == "__main__":
    main()
