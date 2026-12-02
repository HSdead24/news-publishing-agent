"""API 서버 실행:  python -m api

환경변수(.env): API_MODE(live|sample), API_HOST(기본 127.0.0.1), API_PORT(기본 8000), WATCH_ENABLED 등.
"""
import os

import uvicorn


def main() -> None:
    uvicorn.run("api.main:create_app", factory=True, host=os.getenv("API_HOST", "127.0.0.1"),
                port=int(os.getenv("API_PORT", "8000")), log_level="info")


if __name__ == "__main__":
    main()
