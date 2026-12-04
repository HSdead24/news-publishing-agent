"""직제기구표 xlsx → glossary.json 변환·갱신.

사용법 (프로젝트 루트에서):
    python -m glossary.build                       # glossary/ 안의 최신 직제기구표_*.xlsx 사용
    python -m glossary.build 새_직제기구표.xlsx     # 파일 지정
    python -m glossary.build --dry-run             # 저장하지 않고 변경 내역만 확인

조직도가 갱신되면 새 xlsx를 glossary/에 넣고 위 명령을 다시 실행한다.
이전 glossary.json과 비교해 추가·변경·삭제된 항목을 출력한다.

'조직도' 시트는 한글명 셀 오른쪽에 영문명 셀이 있는 구조다(열 간격은 1~2칸으로 다름).
같은 행을 왼쪽부터 읽어 '한글 포함 셀 → 바로 다음 한글 없는 셀'을 한 쌍으로 본다.
원본 영문명은 오탈자도 고치지 않고 그대로 담는다.
같은 한글명에 서로 다른 영문명이 있으면 ambiguous=true로 표시해 담당자 확인 대상으로 둔다.
"""
import argparse
import hashlib
import json
import os
import re
import shutil
import sys
from datetime import datetime
from pathlib import Path

import openpyxl

from .errors import GlossaryError  # noqa: F401  (다른 모듈이 glossary.build에서 가져다 쓴다)

HERE = Path(__file__).resolve().parent
OUT = HERE / "glossary.json"


def glossary_dir() -> Path:
    """현재 용어표(glossary.json)와 이력을 두는 폴더.
    데스크톱 앱은 프로그램 폴더에 쓸 수 없을 수 있어 GLOSSARY_DIR로 사용자 폴더를 지정한다. 비우면 이 패키지 폴더."""
    custom = os.getenv("GLOSSARY_DIR", "").strip()
    return Path(custom) if custom else HERE


def seed_glossary_dir() -> Path:
    """GLOSSARY_DIR에 용어표가 아직 없으면 함께 배포한 기본 용어표를 복사해 둔다. 이미 있으면 그대로 쓴다."""
    target = glossary_dir()
    path = target / "glossary.json"
    if target != HERE and not path.exists() and OUT.exists():
        target.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(OUT, path)
    return path
SHEET = "조직도"
HANGUL = re.compile(r"[가-힣]")


def clean(text) -> str:
    return re.sub(r"\s+", " ", str(text)).strip()


def parse(xlsx: Path):
    try:
        wb = openpyxl.load_workbook(xlsx, data_only=True)
    except Exception as e:  # 엑셀이 아니거나 손상된 파일
        raise GlossaryError(f"엑셀(.xlsx) 파일을 열 수 없습니다. 직제기구표 파일이 맞는지 확인하세요. ({type(e).__name__})") from e
    if SHEET not in wb.sheetnames:
        raise GlossaryError(f"'{SHEET}' 시트를 찾을 수 없습니다. 직제기구표 파일이 맞는지 확인하세요. "
                            f"(있는 시트: {', '.join(wb.sheetnames)})")
    ws = wb[SHEET]

    found: dict[str, dict] = {}  # ko -> {"variants": {en: [sources]}}
    unpaired = []
    for row in ws.iter_rows():
        cells = [(c.coordinate, clean(c.value)) for c in row if c.value not in (None, "")]
        i = 0
        while i < len(cells):
            coord, text = cells[i]
            if not HANGUL.search(text):
                unpaired.append((coord, text))  # 영문만 있고 짝 한글이 없음
                i += 1
                continue
            if i + 1 < len(cells) and not HANGUL.search(cells[i + 1][1]):
                en = cells[i + 1][1]
                v = found.setdefault(text, {"variants": {}})["variants"]
                v.setdefault(en, []).append(f"{SHEET}!{coord}")
                i += 2
            else:
                unpaired.append((coord, text))  # 한글만 있고 영문이 없음
                i += 1

    entries = []
    for ko in sorted(found):
        variants = found[ko]["variants"]
        ens = list(variants)
        entries.append({
            "ko": ko,
            "en": ens[0],
            "sources": variants[ens[0]],
            "ambiguous": len(ens) > 1,
            "alternatives": ens[1:],
        })
    return entries, unpaired


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def make_data(xlsx: Path, entries: list[dict], source_name: str | None = None) -> dict:
    return {
        "meta": {
            "source_file": source_name or xlsx.name,
            "source_sha256": sha256(xlsx),
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        },
        "entries": entries,
    }


def diff(old: list[dict], new: list[dict]):
    o = {e["ko"]: e for e in old}
    n = {e["ko"]: e for e in new}
    added = [k for k in n if k not in o]
    removed = [k for k in o if k not in n]
    changed = [k for k in n if k in o and (o[k]["en"], o[k]["alternatives"]) != (n[k]["en"], n[k]["alternatives"])]
    return added, removed, changed, o, n


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("xlsx", nargs="?", help="직제기구표 xlsx (생략하면 glossary/ 안의 최신 파일)")
    ap.add_argument("--dry-run", action="store_true", help="저장하지 않고 변경 내역만 출력")
    args = ap.parse_args()

    if args.xlsx:
        xlsx = Path(args.xlsx)
    else:
        files = sorted(HERE.glob("직제기구표_*.xlsx"))
        if not files:
            sys.exit("glossary/ 안에 직제기구표_*.xlsx 파일이 없습니다.")
        xlsx = files[-1]  # 파일명 끝의 날짜(YYYYMMDD)가 가장 큰 것

    try:
        entries, unpaired = parse(xlsx)
    except GlossaryError as e:
        sys.exit(str(e))
    old = []
    if OUT.exists():
        old = json.loads(OUT.read_text(encoding="utf-8")).get("entries", [])

    added, removed, changed, o, n = diff(old, entries)
    print(f"원본: {xlsx.name}")
    print(f"항목 {len(entries)}개 (모호 {sum(e['ambiguous'] for e in entries)}개)")
    if old:
        print(f"이전 대비: 추가 {len(added)}, 변경 {len(changed)}, 삭제 {len(removed)}")
        for k in added:
            print(f"  + {k} -> {n[k]['en']}")
        for k in changed:
            print(f"  ~ {k}: {o[k]['en']} -> {n[k]['en']}")
        for k in removed:
            print(f"  - {k} ({o[k]['en']})")
    else:
        print("이전 glossary.json 없음 (최초 생성)")
    for e in entries:
        if e["ambiguous"]:
            print(f"  ! 영문명 2개 이상: {e['ko']} -> {e['en']} / {e['alternatives']}")
    if unpaired:
        print(f"짝이 맞지 않은 셀 {len(unpaired)}개 (확인 필요):")
        for coord, text in unpaired:
            print(f"  ? {coord}: {text}")

    if args.dry_run:
        print("(dry-run: 저장하지 않음)")
        return
    data = make_data(xlsx, entries)
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"저장: {OUT}")


if __name__ == "__main__":
    main()
