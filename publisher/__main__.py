"""명령줄 실행.

    python -m publisher check                                   # WordPress 연결·계정 권한 확인
    python -m publisher publish contracts/approved.sample.json  # 승인본(JSON 파일) 게시 후 결과 대조
"""
import argparse
import json
import sys
from pathlib import Path

from common.config import ConfigError
from common.logging import setup_logging
from common.models import ApprovedArticle, PublishStatus

from .client import PublishError, WordPressClient
from .service import Publisher


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m publisher")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("check", help="WordPress 연결과 게시 권한 확인")
    p = sub.add_parser("publish", help="승인본 JSON 파일을 게시")
    p.add_argument("file")
    args = ap.parse_args(argv)

    try:
        setup_logging()  # 설정 값이 잘못됐으면 여기서 설명과 함께 알린다
        if args.cmd == "check":
            info = WordPressClient.from_settings().check()
            print(f"연결 성공: 계정 '{info['name']}' (역할 {', '.join(info['roles'] or [])})")
            return 0
        data = json.loads(Path(args.file).read_text(encoding="utf-8"))
        data.pop("_note", None)
        approved = ApprovedArticle.model_validate(data)
        pub = Publisher()
        result = pub.publish(approved)
        print(result.model_dump_json(indent=2))
        if result.status is PublishStatus.SUCCESS:
            diffs = pub.verify(approved, result)
            print("결과 대조: " + ("승인본과 일치" if not diffs else " / ".join(diffs)))
            return 0 if not diffs else 2
        return 1
    except (PublishError, ConfigError) as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
