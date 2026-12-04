import io
import json
import shutil
from dataclasses import replace
from pathlib import Path

import openpyxl
import pytest

from common.config import get_settings
from glossary.build import GlossaryError
from glossary.manager import GlossaryManager
from glossary.matcher import Glossary

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def mgr(tmp_path):
    gdir = tmp_path / "glossary"
    gdir.mkdir()
    shutil.copyfile(ROOT / "glossary" / "glossary.json", gdir / "glossary.json")
    return GlossaryManager(replace(get_settings(), data_dir=tmp_path), glossary_dir=gdir)


def modified_xlsx(workbook, change=None, missing_sheet=False) -> bytes:
    wb = openpyxl.load_workbook(io.BytesIO(workbook))
    if change:
        row = next(row for row in wb["조직도"].iter_rows() if row[0].value == "발전홍보팀")
        row[1].value = change
    if missing_sheet:
        wb["조직도"].title = "다른 시트"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def test_current_reports_ambiguous_terms(mgr):
    cur = mgr.current()
    assert cur["entries"] == 257 and cur["ambiguous"][0]["ko"] == "대학원"


def test_preview_same_file_has_no_changes_and_does_not_touch_glossary(mgr, glossary_workbook):
    before = mgr.path.read_text(encoding="utf-8")
    p = mgr.preview(glossary_workbook, "직제기구표_20261007.xlsx")
    assert p["entries"] == 257 and p["added"] == p["changed"] == p["removed"] == []
    assert p["ambiguous"][0]["ko"] == "대학원" and len(p["upload_id"]) == 32
    assert mgr.path.read_text(encoding="utf-8") == before


def test_preview_apply_changes_translation_matching_and_keeps_history(mgr, glossary_workbook):
    new = modified_xlsx(glossary_workbook, "Office of Communications")
    p = mgr.preview(new, "직제기구표_새.xlsx")
    assert p["changed"] == [{"ko": "발전홍보팀", "old_en": "Office of Public Affairs", "new_en": "Office of Communications"}]
    assert Glossary(mgr.path).find("발전홍보팀이")[0].en == "Office of Public Affairs"  # 아직 적용 전

    g = Glossary(mgr.path)  # 적용 전에 만들어 둔 매처가 파일 변경을 알아채는지도 확인한다
    assert g.find("발전홍보팀이")[0].en == "Office of Public Affairs"
    r = mgr.apply(p["upload_id"], "직제기구표_새.xlsx")
    assert r["applied"] and r["entries"] == 257 and r["history_id"]
    assert g.find("발전홍보팀이")[0].en == "Office of Communications"  # 다음 번역부터 반영
    assert mgr.current()["source_file"] == "직제기구표_새.xlsx"
    assert [h["history_id"] for h in mgr.history()] == [r["history_id"]]
    assert list(mgr.sources_dir.glob("*직제기구표_새.xlsx"))  # 원본 파일 보관


def test_rollback_restores_previous_and_is_itself_reversible(mgr, glossary_workbook):
    p = mgr.preview(modified_xlsx(glossary_workbook, "Office of Communications"), "새.xlsx")
    applied = mgr.apply(p["upload_id"], "새.xlsx")
    back = mgr.rollback(applied["history_id"])
    assert back["rolled_back"] and Glossary(mgr.path).find("발전홍보팀이")[0].en == "Office of Public Affairs"
    assert len(mgr.history()) == 2  # 되돌리기 전 상태도 보관되어 다시 되돌릴 수 있다
    mgr.rollback(back["saved_previous_as"])
    assert Glossary(mgr.path).find("발전홍보팀이")[0].en == "Office of Communications"


def test_invalid_files_are_rejected_with_readable_messages(mgr, glossary_workbook):
    with pytest.raises(GlossaryError, match="엑셀"):
        mgr.preview(b"not an excel file", "x.xlsx")
    with pytest.raises(GlossaryError, match="조직도"):
        mgr.preview(modified_xlsx(glossary_workbook, missing_sheet=True), "x.xlsx")
    with pytest.raises(GlossaryError, match="빈 파일"):
        mgr.preview(b"", "x.xlsx")
    assert not list(mgr.upload_dir.glob("*.xlsx"))  # 거부된 파일은 남기지 않는다
    assert mgr.current()["entries"] == 257  # 용어표는 그대로


def test_apply_and_rollback_validate_ids(mgr):
    with pytest.raises(GlossaryError):
        mgr.apply("../../etc/passwd")
    with pytest.raises(GlossaryError, match="찾을 수 없습니다"):
        mgr.apply("0" * 32)
    with pytest.raises(GlossaryError):
        mgr.rollback("../x")
    with pytest.raises(GlossaryError, match="찾을 수 없습니다"):
        mgr.rollback("20200101-000000")


def test_desktop_app_keeps_the_glossary_in_its_own_folder(tmp_path, monkeypatch):
    """데스크톱 앱은 GLOSSARY_DIR(사용자 폴더)에 용어표를 두고, 처음에는 함께 배포한 기본 용어표를 복사한다."""
    from glossary.build import OUT
    target = tmp_path / "glossary"
    monkeypatch.setenv("GLOSSARY_DIR", str(target))
    settings = replace(get_settings(), data_dir=tmp_path / "data")
    mgr = GlossaryManager(settings)
    assert mgr.path == target / "glossary.json"
    assert mgr.path.read_bytes() == OUT.read_bytes()          # 기본 용어표를 복사
    assert Glossary().path == mgr.path                         # 번역 단계도 같은 파일을 쓴다

    mgr.path.write_text(json.dumps({"meta": {"source_file": "새 직제기구표.xlsx"}, "entries": []}), encoding="utf-8")
    assert GlossaryManager(settings).current()["source_file"] == "새 직제기구표.xlsx"  # 다시 켜도 덮어쓰지 않는다
