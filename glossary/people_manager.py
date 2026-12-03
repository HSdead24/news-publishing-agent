"""인명 표기표의 엑셀 검증과 전체 교체."""
import json
import threading
from io import BytesIO
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.parse import urlsplit
from uuid import uuid4
from zipfile import BadZipFile, ZipFile
from xml.etree.ElementTree import ParseError

from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from common.store import now_kst

from .errors import GlossaryError
from .people import PEOPLE_PATH, people_path, read_people

HEADERS = ("한글명", "영문명", "구분용 직함", "출처 URL")
MAX_PEOPLE_UPLOAD = 5 * 1024 * 1024
MAX_WORKBOOK_CONTENT = 40 * 1024 * 1024
MAX_ROWS = 5000


def _parse_workbook(content: bytes, filename: str) -> list[dict]:
    if Path(filename).suffix.lower() != ".xlsx" or not content:
        raise GlossaryError("비어 있지 않은 인명 표기표(.xlsx)를 선택해 주세요.")
    if len(content) > MAX_PEOPLE_UPLOAD:
        raise GlossaryError("인명 표기표는 5MB 이하의 .xlsx 파일이어야 합니다.")
    try:
        with ZipFile(BytesIO(content)) as archive:
            if sum(entry.file_size for entry in archive.infolist()) > MAX_WORKBOOK_CONTENT:
                raise GlossaryError("엑셀 파일 안의 데이터가 너무 큽니다.")
        workbook = load_workbook(BytesIO(content), read_only=True, keep_links=False)
    except GlossaryError:
        raise
    except (BadZipFile, InvalidFileException, OSError, KeyError, ValueError, ParseError) as e:
        raise GlossaryError("인명 표기표 엑셀 파일을 읽을 수 없습니다.") from e

    try:
        rows = workbook.worksheets[0].iter_rows(max_col=4)
        headings = next(rows, ())
        if tuple(str(cell.value or "").strip() for cell in headings) != HEADERS:
            raise GlossaryError(f"첫 번째 시트의 첫 행을 {', '.join(HEADERS)} 순서로 작성해 주세요.")

        people = {}
        for index, cells in enumerate(rows, start=2):
            if index > MAX_ROWS + 1:
                raise GlossaryError(f"인명 표기표는 최대 {MAX_ROWS:,}행까지 적용할 수 있습니다.")
            if all(cell.value is None or cell.value == "" for cell in cells):
                continue
            if any(cell.data_type == "f" or not isinstance(cell.value, str) or not cell.value.strip()
                   for cell in cells):
                raise GlossaryError(f"{index}행의 네 항목에 수식 없이 텍스트를 입력해 주세요.")

            ko, en, title, source_url = (cell.value.strip() for cell in cells)
            if any(len(value) > maximum for value, maximum in zip((ko, en, title, source_url), (80, 200, 80, 2000))):
                raise GlossaryError(f"{index}행의 이름, 직함 또는 출처 URL이 너무 깁니다.")
            if any(character in value for value in (ko, en, title) for character in "<>\r\n"):
                raise GlossaryError(f"{index}행의 이름과 직함에는 줄바꿈과 HTML을 넣을 수 없습니다.")
            try:
                source = urlsplit(source_url)
                valid_source = source.scheme in ("https", "http") and source.hostname and not source.username
            except ValueError:
                valid_source = False
            if not valid_source or any(character.isspace() for character in source_url):
                raise GlossaryError(f"{index}행의 출처 URL에 http 또는 https 주소를 입력해 주세요.")

            ko, en, title = (" ".join(value.split()) for value in (ko, en, title))
            key = (ko, title)
            if key in people:
                raise GlossaryError(f"{index}행의 한글명과 직함 조합이 중복됩니다. 한 행에 하나의 영문명을 입력해 주세요.")
            people[key] = {"ko": ko, "en": en, "title": title, "source_url": source_url}
        if not people:
            raise GlossaryError("인명 표기표에 인명을 한 행 이상 입력해 주세요.")
        return list(people.values())
    except GlossaryError:
        raise
    except (IndexError, KeyError, ParseError, ValueError) as e:
        raise GlossaryError("인명 표기표의 시트를 읽을 수 없습니다.") from e
    finally:
        workbook.close()


def _table(data: dict) -> dict:
    meta = data["meta"]
    items = [{
        "ko": entry["ko"],
        "en": entry["en"],
        "title": entry.get("title", entry.get("context", "")),
        "source_url": entry.get("source_url", meta.get("source_en")),
    } for entry in data["entries"]]
    return {"source_file": meta.get("source_file"), "applied_at": meta.get("applied_at"),
            "entries": len(items), "items": items}


class PeopleManager:
    def __init__(self, data_dir: Path, *, sample: bool = False):
        self.path = people_path(data_dir, sample)
        self._lock = threading.Lock()
        self._preview = None

    def _current_data(self) -> dict:
        return read_people(self.path if self.path.exists() else PEOPLE_PATH)

    def current(self) -> dict:
        return _table(self._current_data())

    def preview(self, content: bytes, filename: str) -> dict:
        entries = _parse_workbook(content, filename)
        with self._lock:
            active = self._current_data()
            before = {(entry["ko"], entry["title"]): entry for entry in _table(active)["items"]}
            after = {(entry["ko"], entry["title"]): entry for entry in entries}
            upload_id = uuid4().hex
            self._preview = (upload_id, active["meta"].get("upload_id"), Path(filename).name, entries)
            return {
                "upload_id": upload_id, "filename": Path(filename).name, "entries": len(entries),
                "added": [entry for key, entry in after.items() if key not in before],
                "removed": [entry for key, entry in before.items() if key not in after],
                "changed": [{"before": before[key], "after": entry} for key, entry in after.items()
                            if key in before and entry != before[key]],
            }

    def apply(self, upload_id: str) -> dict:
        with self._lock:
            active = self._current_data()
            revision = active["meta"].get("upload_id")
            if upload_id and revision == upload_id:
                return _table(active)
            if self._preview is None or self._preview[0] != upload_id or self._preview[1] != revision:
                raise GlossaryError("적용할 미리보기가 만료되었습니다. 파일을 다시 올려 변경 내역을 확인해 주세요.")

            _, _, filename, entries = self._preview
            data = {"meta": {"upload_id": upload_id, "source_file": filename, "applied_at": now_kst()},
                    "entries": entries}
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False) as handle:
                temporary = Path(handle.name)
                try:
                    json.dump(data, handle, ensure_ascii=False, indent=2)
                    handle.close()
                    temporary.replace(self.path)
                finally:
                    temporary.unlink(missing_ok=True)
            self._preview = None
            return _table(data)
