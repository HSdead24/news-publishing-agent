"""모델에 보내는 지시문. 규칙을 바꾸려면 이 파일만 고치면 된다."""
import json

from .segments import Segment

# 인명 표기 방식(임시 결정, 합의사항 6-1). 담당자와 협의해 바꿀 수 있다.
NAME_STYLE = ("Korean personal names: use Revised Romanization with a hyphenated given name and Western order, "
              "e.g. 임지봉 → Ji-bong Lim. Do not flag personal names.")

COMMON_RULES = f"""
Rules
1. Faithfulness: do not add, omit, or embellish information. Keep every number, date, unit, quotation and proper noun.
2. Official names: whenever the glossary below gives an English name for a Korean term, use that English name EXACTLY
   (same wording and capitalization). Never paraphrase it.
3. Not decided by you: (a) glossary entries marked "미확정" (ambiguous), and (b) names of units that clearly belong to
   Sogang University itself (departments, colleges, schools, centers, institutes, offices, teams, committees) that are
   NOT in the glossary. For these, do NOT invent an official name. Use a plain literal translation, and list the term
   in flagged_terms with the exact English wording you used (tentative_en, copied exactly as it appears in your text).
   Do NOT flag: people, degrees/titles, external organizations (other universities, companies, agencies, journals),
   places, events, or generic words.
4. {NAME_STYLE}
5. Dates: render like "Tuesday, November 17" when a weekday is given. Keep the year as in the source.
6. Inline HTML: segments may contain <strong>, <em>, <a href>, <br>, <sup>, <sub>. Keep these tags around the
   corresponding words, never change href values, never translate URLs/e-mail addresses, never add other tags.
7. Segment ids must be returned unchanged, and every segment must be returned.
8. Photo captions are short noun phrases without a final period; "(좌측부터)" → "(From left)".
9. Tone: clear, formal university-news English.
""".strip()

TRANSLATE_SYSTEM = (
    "You are a professional Korean-to-English translator for the Office of Public Affairs of Sogang University. "
    "You translate Korean news articles from the university website into publication-ready English.\n\n" + COMMON_RULES)

PROOFREAD_SYSTEM = (
    "You are a senior bilingual (Korean/English) editor for the Office of Public Affairs of Sogang University. "
    "You receive the Korean original and an English draft of the same article, segment by segment. "
    "Compare them carefully: fix mistranslations, omissions, additions, wrong numbers or names, terminology, "
    "and then polish English grammar, word choice and style. Change only what needs changing; if a segment is already "
    "correct, return it unchanged.\n\n" + COMMON_RULES +
    "\n10. In `changes`, give one short note in Korean per segment you changed (what you fixed and why).")


def _glossary_block(hints: list[str]) -> str:
    if not hints:
        return "Glossary: (no glossary terms were found in this article)"
    return "Glossary (Korean → official English):\n" + "\n".join(f"- {h}" for h in hints)


def translate_prompt(title_ko: str, segments: list[Segment], hints: list[str]) -> str:
    payload = {"title": title_ko, "segments": [{"id": s.id, "ko": s.html} for s in segments]}
    return (f"{_glossary_block(hints)}\n\nTranslate the title and every segment into English. "
            f"Call the tool with the result.\n\n<article>\n{json.dumps(payload, ensure_ascii=False)}\n</article>")


def proofread_prompt(title_ko: str, title_en: str, pairs: list[tuple[Segment, str]], hints: list[str],
                     flagged: list[dict]) -> str:
    payload = {
        "title": {"ko": title_ko, "en": title_en},
        "segments": [{"id": s.id, "ko": s.html, "en": en} for s, en in pairs],
        "flagged_terms_from_draft": flagged,
    }
    return (f"{_glossary_block(hints)}\n\nReview and correct the English draft. Return the corrected title and every "
            f"segment, the segments you changed in `changes`, and the final flagged_terms (keep the draft's flags that "
            f"still apply, fix tentative_en to match your final wording, and add any you find).\n\n"
            f"<article>\n{json.dumps(payload, ensure_ascii=False)}\n</article>")


def correction_message(errors: list[str]) -> str:
    return ("Your previous answer had problems:\n" + "\n".join(f"- {e}" for e in errors) +
            "\nReturn the complete, corrected result again (all segments).")


FLAG_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {"term_ko": {"type": "string"}, "tentative_en": {"type": "string"}},
        "required": ["term_ko", "tentative_en"],
        "additionalProperties": False,
    },
}
SEGMENT_SCHEMA = {
    "type": "array",
    "items": {
        "type": "object",
        "properties": {"id": {"type": "string"}, "text": {"type": "string"}},
        "required": ["id", "text"],
        "additionalProperties": False,
    },
}
TRANSLATE_SCHEMA = {
    "type": "object",
    "properties": {"title": {"type": "string"}, "segments": SEGMENT_SCHEMA, "flagged_terms": FLAG_SCHEMA},
    "required": ["title", "segments", "flagged_terms"],
    "additionalProperties": False,
}
PROOFREAD_SCHEMA = {
    "type": "object",
    "properties": {
        "title": {"type": "string"},
        "segments": SEGMENT_SCHEMA,
        "changes": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {"id": {"type": "string"}, "note": {"type": "string"}},
                "required": ["id", "note"],
                "additionalProperties": False,
            },
        },
        "flagged_terms": FLAG_SCHEMA,
    },
    "required": ["title", "segments", "changes", "flagged_terms"],
    "additionalProperties": False,
}
