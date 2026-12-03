"""공식 영문 인명을 주변 직함으로 동명이인과 구분한다."""
import json
import re
from dataclasses import dataclass
from pathlib import Path

from .errors import GlossaryError
from .matcher import _HANGUL, _WORDCHAR, PARTICLES, Match

PEOPLE_PATH = Path(__file__).resolve().parent / "people.json"
WINDOW = 8  # 기존 목록의 정규식이 직함을 찾는 범위
TITLE_PARTICLES = "|".join(map(re.escape, PARTICLES))


@dataclass
class PersonMatch(Match):
    title: str = ""


def people_path(data_dir: Path, sample: bool = False) -> Path:
    return data_dir / ("sample-people" if sample else "people") / "people.json"


def read_people(path: Path) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data["meta"], dict) or not isinstance(data["entries"], list):
            raise ValueError("invalid people table")
        return data
    except (ValueError, KeyError, TypeError) as e:
        raise GlossaryError("인명 표기표 파일이 손상되었습니다. 새 인명 표기표를 적용해 주세요.") from e


class PeopleDirectory:
    def __init__(self, path: Path | None = None, fallback: Path | None = None):
        self.path = Path(path) if path else PEOPLE_PATH
        self.fallback = fallback or self.path
        self._file_version = None
        self._entries: list[dict] = []

    def _load(self) -> None:
        path = self.path if self.path.exists() else self.fallback
        try:
            info = path.stat()
        except FileNotFoundError:
            self._entries, self._file_version = [], None
            return
        version = (path, info.st_ino, info.st_mtime_ns)
        if version == self._file_version:
            return

        try:
            data = read_people(path)
            default_url = data["meta"].get("source_en", "")
            entries = []
            for entry in data["entries"]:
                title = re.escape(entry.get("title", ""))
                legacy = "context" in entry
                entries.append({
                    "ko": entry["ko"], "en": entry["en"], "note": entry.get("note", ""),
                    "title": entry.get("title", ""),
                    "source_url": entry.get("source_url", default_url),
                    "context": re.compile(entry["context"] if legacy else title),
                    "after": None if legacy else re.compile(rf"[ \t]*{title}(?:{TITLE_PARTICLES})?(?!\w)"),
                    "before": None if legacy else re.compile(rf"(?<!\w){title}[ \t]+$"),
                })
            self._entries = entries
        except (ValueError, KeyError, TypeError, re.error) as e:
            raise GlossaryError("인명 표기표의 이름 또는 직함을 읽을 수 없습니다.") from e
        self._file_version = version

    def find(self, text: str) -> list[PersonMatch]:
        self._load()
        candidates: dict[tuple[int, int], list[tuple[int, PersonMatch]]] = {}
        for entry in self._entries:
            for occurrence in re.finditer(re.escape(entry["ko"]), text):
                start, end = occurrence.span()
                if start > 0 and _WORDCHAR.match(text[start - 1]):
                    continue
                suffix = text[end:]
                if suffix and _HANGUL.match(suffix[0]) and not (
                    any(suffix.startswith(particle) for particle in PARTICLES) or entry["context"].match(suffix)
                ):
                    continue

                if entry["after"] is not None:
                    # 이름 바로 뒤의 직함을 앞에 있는 직함보다 우선한다.
                    if entry["after"].match(suffix):
                        proximity = 3
                    elif entry["before"].search(text[:start]):
                        proximity = 2
                    else:
                        continue
                elif entry["context"].search(text[max(0, start - WINDOW):end + WINDOW]):
                    proximity = 1
                else:
                    continue

                source = [entry["source_url"]] if entry["source_url"] else []
                match = PersonMatch(entry["ko"], entry["en"], start, end, sources=source,
                                    note=entry["note"], title=entry["title"])
                candidates.setdefault((start, end), []).append((proximity, match))

        out = []
        for hits in candidates.values():
            closest = max(proximity for proximity, _ in hits)
            names = {match.en: match for proximity, match in hits if proximity == closest}
            if len(names) == 1:
                out.append(next(iter(names.values())))
        return sorted(out, key=lambda match: match.start)

    def hints(self, text: str) -> list[str]:
        return list(dict.fromkeys(
            f"Personal name: {match.ko} → {match.en} (only for the person with the title {match.title})"
            if match.title else f"Personal name: {match.ko} → {match.en} (when the matching title is nearby)"
            for match in self.find(text)
        ))
