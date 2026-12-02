"""서강대 캠퍼스 건물의 공식 영문명 (서강대 공식 홈페이지의 캠퍼스 안내 페이지에서 짝지은 것).

직제기구표에는 건물이 없어서, 번역 모델이 건물 이름을 지어내는 일이 있었다. (예: 마태오관 → Matteo Ricci Hall,
공식 영문명은 Matthew Hall) 이 목록은 공식 사이트의 근거(출처 주소)가 있으므로 확인된 명칭과 같은 방식으로 번역 힌트로 쓰고,
번역이 다른 이름을 쓰면 출처와 함께 담당자에게 알린다.
우선순위: 직제기구표 > 담당자가 확인한 명칭 > 건물 목록.
"""
import json
from pathlib import Path

from .errors import GlossaryError
from .matcher import Match, find_terms

BUILDINGS_PATH = Path(__file__).resolve().parent / "buildings.json"


class CampusBuildings:
    def __init__(self, path: Path | None = None):
        self.path = Path(path) if path else BUILDINGS_PATH
        self._mtime = None
        self._entries: dict[str, dict] = {}
        self.meta: dict = {}

    def _load(self) -> None:
        try:
            mtime = self.path.stat().st_mtime_ns
        except FileNotFoundError:
            self._entries, self.meta, self._mtime = {}, {}, None  # 건물 목록이 없어도 번역은 된다
            return
        if mtime == self._mtime:
            return
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            url = data["meta"]["source_en"]
            self._entries = {e["ko"]: {"en": e["en"], "ambiguous": False, "alternatives": [], "sources": [url], "note": "서강대 공식 홈페이지의 캠퍼스 안내"}
                             for e in data["entries"]}
        except (ValueError, KeyError, TypeError) as e:
            raise GlossaryError("건물 목록 파일(glossary/buildings.json)이 손상되었습니다. 파일을 고치거나 지워 주세요.") from e
        self.meta, self._mtime = data["meta"], mtime

    def find(self, text: str) -> list[Match]:
        self._load()
        return find_terms(text, self._entries)

    def list(self) -> list[dict]:
        self._load()
        return [{"ko": k, "en": v["en"], "source": v["sources"][0]} for k, v in self._entries.items()]
