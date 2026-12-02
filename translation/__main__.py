"""명령줄 실행.

    python -m translation run 551959                    # 수집 → 번역 → 교정 → 초안 출력
    python -m translation run 551959 --skip-proofread   # 교정 없이 번역까지만 (OpenAI 키 없이 점검할 때)
    python -m translation run 551959 --force            # 저장된 수집·번역·교정 결과를 무시하고 처음부터 다시
    python -m translation run 551959 --summary          # 전체 JSON 대신 짧은 요약(검토·공유용)
"""
import argparse
import sys

from collector.client import CollectError
from collector.service import CollectorService
from common.config import ConfigError
from common.logging import setup_logging

from .base import TranslateError
from .factory import make_proofreader, make_translator
from .pipeline import TranslationPipeline
from .summary import format_summary


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m translation")
    sub = ap.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="기사 한 건을 번역·교정해 초안 만들기")
    r.add_argument("article_id")
    r.add_argument("--force", action="store_true", help="저장된 수집·번역·교정 결과를 쓰지 않고 다시 실행 (사진은 재사용)")
    r.add_argument("--summary", action="store_true", help="전체 JSON 대신 짧은 요약을 출력")
    r.add_argument("--skip-proofread", action="store_true", help="ChatGPT 교정을 건너뜀")
    args = ap.parse_args(argv)

    try:
        setup_logging()  # 설정 값이 잘못됐으면 여기서 설명과 함께 알린다
        article = CollectorService().fetch(args.article_id, force=args.force)
        pipeline = TranslationPipeline(
            make_translator(), None if args.skip_proofread else make_proofreader())
        draft = pipeline.run(article, force=args.force)
    except (CollectError, TranslateError, ConfigError) as e:
        print(f"오류: {e}", file=sys.stderr)
        return 1
    if args.summary:
        notes = []
        for stage in ("translate", "proofread"):
            payload = pipeline.store.get_stage(article.article_id, stage) or {}
            notes = payload.get("notes", notes)
        print(format_summary(draft, article.warnings, notes))
        return 0
    print(draft.model_dump_json(indent=2))
    if draft.confirm_items:
        print(f"\n담당자 확인 필요 {len(draft.confirm_items)}건: "
              + ", ".join(f"{i.term_ko}({i.reason})" for i in draft.confirm_items), file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
