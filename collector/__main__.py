"""명령줄 실행.

    python -m collector search --from 2026-11-01 --to 2026-11-30 [--board news people research]
    python -m collector fetch 551968
    python -m collector watch [--once]
    python -m collector check                       # 실서버 점검(읽기 전용): 2페이지 이후, 정렬, 날짜 경계, 상세·사진
    python -m collector scan [--from D --to D]      # 기사 유형 탐색: 표·영상·사진 많은 기사 등 번역 시험용 기사 고르기
"""
import argparse
import sys
from datetime import date

from common.config import ConfigError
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
    f.add_argument("--force", action="store_true", help="저장된 수집 결과를 버리고 본문을 다시 정제 (사진은 재사용)")
    w = sub.add_parser("watch", help="신규 기사 정기 감시")
    w.add_argument("--once", action="store_true", help="한 번만 확인하고 종료")
    sub.add_parser("check", help="실서버 점검 (읽기 전용, 약 25번 요청)")
    sc = sub.add_parser("scan", help="기사 유형 탐색 (읽기 전용, 기사 수만큼 요청)")
    sc.add_argument("--from", dest="date_from", type=date.fromisoformat, metavar="YYYY-MM-DD", help="기본: 오늘 기준 31일 전")
    sc.add_argument("--to", dest="date_to", type=date.fromisoformat, metavar="YYYY-MM-DD", help="기본: 오늘")
    sc.add_argument("--limit", type=int, default=60, help="확인할 기사 수 상한 (기본 60)")
    args = ap.parse_args(argv)

    try:
        setup_logging()  # 설정 값이 잘못됐으면 여기서 설명과 함께 알린다
        if args.cmd == "search":
            boards = [BOARD_NAMES[b] for b in args.board] if args.board else None
            for a in CollectorService().search(args.date_from, args.date_to, boards):
                print(f"{a.article_id}\t{a.board.value}\t{a.published_date}\t{a.title_ko}")
        elif args.cmd == "check":
            from .check import main_check
            return main_check()
        elif args.cmd == "scan":
            from .scan import main_scan
            return main_scan(args.date_from, args.date_to, args.limit)
        elif args.cmd == "fetch":
            a = CollectorService().fetch(args.article_id, force=args.force)
            print(f"{a.article_id} {a.title_ko}\n사진 {len(a.photos)}장, 경고 {len(a.warnings)}건\n")
            print(a.body_html)
        else:
            watcher = Watcher()
            if args.once:
                for board, res in watcher.run_once().items():
                    print(f"{board.value}: 신규 {len(res.new)}건" + (f" (오류: {res.error})" if res.error else ""))
            else:
                watcher.run_forever()
    except (CollectError, ConfigError, ValueError) as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
