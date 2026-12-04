import io
import json
from pathlib import Path

import openpyxl
import pytest


@pytest.fixture(scope="session")
def glossary_workbook():
    """앱에 포함된 용어표로 업로드 테스트에 사용할 Excel을 만든다."""
    path = Path(__file__).resolve().parents[1] / "glossary" / "glossary.json"
    entries = json.loads(path.read_text(encoding="utf-8"))["entries"]
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = "조직도"
    for entry in entries:
        for english in [entry["en"], *entry.get("alternatives", [])]:
            sheet.append([entry["ko"], english])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()
