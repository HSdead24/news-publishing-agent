"""용어표 화면 갱신: 업로드 → 변경 내역 미리보기 → 적용 → (필요하면) 되돌리기.

- 미리보기는 아무것도 바꾸지 않는다. 업로드한 파일은 임시 번호(upload_id)로 보관해 두고, 적용할 때 같은 파일을 쓴다.
- 적용하면 이전 용어표를 glossary/history/ 에 보관한 뒤 새 용어표로 바꾼다. 번역 단계는 파일이 바뀐 것을 알아채고
  다음 번역부터 새 용어표를 쓴다. 이미 만든 초안은 자동으로 바뀌지 않는다.
- 되돌리기도 되돌리기 전 상태를 보관하므로 다시 되돌릴 수 있다.
"""
import json
import re
import shutil
import uuid
from datetime import datetime
from pathlib import Path

from common.config import Settings, get_settings
from common.logging import get_logger

from .build import GlossaryError, diff, make_data, parse, seed_glossary_dir

log = get_logger("glossary")
_ID = re.compile(r"^[0-9a-f]{32}$")
_HIST = re.compile(r"^\d{8}-\d{6}(-\d+)?$")
MIN_ENTRIES = 20  # 이보다 적으면 직제기구표가 아니라고 본다
MAX_UPLOAD_BYTES = 10 * 1024 * 1024  # 직제기구표는 수십 KB다. 너무 큰 파일은 잘못 올린 것이다


class GlossaryManager:
    def __init__(self, settings: Settings | None = None, glossary_dir: Path | None = None):
        self.settings = settings or get_settings()
        # 폴더를 정하지 않으면 GLOSSARY_DIR(데스크톱 앱) 또는 glossary/ 패키지 폴더
        self.dir = Path(glossary_dir) if glossary_dir else seed_glossary_dir().parent
        self.path = self.dir / "glossary.json"
        self.history_dir = self.dir / "history"
        self.sources_dir = self.dir / "sources"
        self.upload_dir = self.settings.data_dir / "glossary_uploads"

    # --- 현재 상태 ---------------------------------------------
    def _read(self) -> dict:
        if not self.path.exists():
            return {"meta": {}, "entries": []}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            data["meta"], data["entries"]
            return data
        except (ValueError, KeyError, TypeError) as e:
            raise GlossaryError("현재 용어표 파일이 손상되었습니다. 이전 버전으로 되돌리거나 직제기구표를 다시 올려 주세요.") from e

    def current(self) -> dict:
        data = self._read()
        entries = data["entries"]
        return {"source_file": data["meta"].get("source_file"), "generated_at": data["meta"].get("generated_at"),
                "entries": len(entries),
                "ambiguous": [{"ko": e["ko"], "en": e["en"], "alternatives": e.get("alternatives", [])}
                              for e in entries if e.get("ambiguous")]}

    # --- 미리보기 ----------------------------------------------
    def preview(self, content: bytes, filename: str) -> dict:
        if not content:
            raise GlossaryError("빈 파일입니다.")
        if len(content) > MAX_UPLOAD_BYTES:
            raise GlossaryError("파일이 너무 큽니다. 10MB 이하의 직제기구표(.xlsx)만 올릴 수 있습니다.")
        self.upload_dir.mkdir(parents=True, exist_ok=True)
        upload_id = uuid.uuid4().hex
        path = self.upload_dir / f"{upload_id}.xlsx"
        path.write_bytes(content)
        try:
            entries, unpaired = self._parse_checked(path)
        except GlossaryError:
            path.unlink(missing_ok=True)
            raise
        old = self._read()["entries"]
        added, removed, changed, o, n = diff(old, entries)
        warnings = []
        if old and len(entries) < len(old) * 0.5:
            warnings.append(f"항목이 {len(old)}개에서 {len(entries)}개로 절반 이하로 줄었습니다. 올바른 파일인지 확인하세요.")
        if unpaired:
            warnings.append(f"한글명과 영문명이 짝지어지지 않은 칸이 {len(unpaired)}개 있습니다. (제외됨)")
        return {
            "upload_id": upload_id, "filename": filename, "entries": len(entries),
            "added": [{"ko": k, "en": n[k]["en"]} for k in added],
            "changed": [{"ko": k, "old_en": o[k]["en"], "new_en": n[k]["en"]} for k in changed],
            "removed": [{"ko": k, "en": o[k]["en"]} for k in removed],
            "ambiguous": [{"ko": e["ko"], "en": e["en"], "alternatives": e["alternatives"]}
                          for e in entries if e["ambiguous"]],
            "unpaired_cells": [{"cell": c, "text": t} for c, t in unpaired],
            "warnings": warnings,
        }

    def _parse_checked(self, xlsx: Path):
        entries, unpaired = parse(xlsx)
        if len(entries) < MIN_ENTRIES:
            raise GlossaryError(f"기관 이름을 {len(entries)}개만 찾았습니다. 직제기구표 파일이 맞는지 확인하세요. "
                                f"(한글명 옆에 영문명이 있는 '조직도' 시트가 필요합니다)")
        return entries, unpaired

    # --- 적용 --------------------------------------------------
    def apply(self, upload_id: str, filename: str | None = None) -> dict:
        if not _ID.match(upload_id or ""):
            raise GlossaryError("올바르지 않은 업로드 번호입니다.")
        path = self.upload_dir / f"{upload_id}.xlsx"
        if not path.exists():
            raise GlossaryError("업로드한 파일을 찾을 수 없습니다. 파일을 다시 올려 미리보기부터 진행하세요.")
        entries, _ = self._parse_checked(path)
        before = self.current()
        history_id = self._archive_current()
        self.sources_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        safe = re.sub(r"[^\w.\-가-힣]", "_", filename or "직제기구표.xlsx")
        shutil.copyfile(path, self.sources_dir / f"{stamp}_{safe}")  # 원본 파일도 보관
        data = make_data(path, entries, source_name=filename or "직제기구표.xlsx")
        self._write(data)
        path.unlink(missing_ok=True)
        log.info("용어표 갱신: %s → %d개 (이전 %s개, 보관 %s)", data["meta"]["source_file"], len(entries),
                 before["entries"], history_id)
        return {"applied": True, "entries": len(entries), "previous_entries": before["entries"],
                "history_id": history_id, "source_file": data["meta"]["source_file"]}

    # --- 이력·되돌리기 -----------------------------------------
    def _archive_current(self) -> str | None:
        if not self.path.exists():
            return None
        self.history_dir.mkdir(parents=True, exist_ok=True)
        base = datetime.now().strftime("%Y%m%d-%H%M%S")
        hid, n = base, 1
        while (self.history_dir / f"{hid}.json").exists():
            n += 1
            hid = f"{base}-{n}"
        shutil.copyfile(self.path, self.history_dir / f"{hid}.json")
        return hid

    def history(self) -> list[dict]:
        out = []
        if self.history_dir.exists():
            for f in sorted(self.history_dir.glob("*.json"), reverse=True):
                try:
                    d = json.loads(f.read_text(encoding="utf-8"))
                except ValueError:
                    continue
                out.append({"history_id": f.stem, "source_file": d.get("meta", {}).get("source_file"),
                            "generated_at": d.get("meta", {}).get("generated_at"), "entries": len(d.get("entries", []))})
        return out

    def rollback(self, history_id: str) -> dict:
        if not _HIST.match(history_id or ""):
            raise GlossaryError("올바르지 않은 이력 번호입니다.")
        src = self.history_dir / f"{history_id}.json"
        if not src.exists():
            raise GlossaryError("해당 이력을 찾을 수 없습니다.")
        data = json.loads(src.read_text(encoding="utf-8"))
        saved = self._archive_current()  # 되돌리기 전 상태도 보관해 다시 되돌릴 수 있게
        self._write(data)
        log.info("용어표 되돌리기: %s (되돌리기 전 상태 보관 %s)", history_id, saved)
        return {"rolled_back": True, "entries": len(data["entries"]), "source_file": data["meta"].get("source_file"),
                "saved_previous_as": saved}

    def _write(self, data: dict) -> None:
        tmp = self.path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        tmp.replace(self.path)  # 한 번에 교체해 중간 상태의 파일이 읽히지 않게 한다
