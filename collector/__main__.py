"""명령줄 실행.

    python -m collector search --from 2026-11-01 --to 2026-11-30 [--board news people research]
    python -m collector fetch 551968
    python -m collector watch [--once]
"""
import argparse
import sys
from datetime import date

from common.logging import setup_logging

from .client import CollectError
from .parser import BOARD_BY_CONFIG
from .service import CollectorService
from .watcher import Watcher

BOARD_NAMES = {b.value: b for b in BOARD_BY_CONFIG.values()}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m collector")
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("search", help="기간으로 기사 목록 조회")
    s.add_argument("--from", dest="date_from", required=True, type=date.fromisoformat, metavar="YYYY-MM-DD")
    s.add_argument("--to", dest="date_to", required=True, type=date.fromisoformat, metavar="YYYY-MM-DD")
    s.add_argument("--board", nargs="*", choices=list(BOARD_NAMES), help="생략하면 전체")
    f = sub.add_parser("fetch", help="기사 한 건의 본문·사진·캡션 수집")
    f.add_argument("article_id")
    w = sub.add_parser("watch", help="신규 기사 정기 감시")
    w.add_argument("--once", action="store_true", help="한 번만 확인하고 종료")
    args = ap.parse_args(argv)

    setup_logging()
    try:
        if args.cmd == "search":
            boards = [BOARD_NAMES[b] for b in args.board] if args.board else None
            for a in CollectorService().search(args.date_from, args.date_to, boards):
                print(f"{a.article_id}\t{a.board.value}\t{a.published_date}\t{a.title_ko}")
        elif args.cmd == "fetch":
            a = CollectorService().fetch(args.article_id)
            print(f"{a.article_id} {a.title_ko}\n사진 {len(a.photos)}장, 경고 {len(a.warnings)}건\n")
            print(a.body_html)
        else:
            watcher = Watcher()
            if args.once:
                for board, res in watcher.run_once().items():
                    print(f"{board.value}: 신규 {len(res.new)}건" + (f" (오류: {res.error})" if res.error else ""))
            else:
                watcher.run_forever()
    except (CollectError, ValueError) as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
