"""모델에 보내는 지시문. 규칙을 바꾸려면 이 파일만 고치면 된다."""
import json

from .segments import Segment

# 인명 표기 방식(임시 결정, 합의사항 6-1). 담당자와 협의해 바꿀 수 있다.
NAME_STYLE = ("Korean personal names: write the family name first and the given name after it with a hyphen, "
              "as Sogang University's own English website does (심종혁 → Sim Jong-hyeok). Use Revised Romanization, but keep the "
              "conventional spelling of very common surnames (Kim, Lee, Park, Choi, Lim, Jung, Kang...). If the glossary gives "
              "a person's English name, use it exactly. Spell the same person the same way throughout. Do not flag personal names.")

COMMON_RULES = f"""
Rules
1. Faithfulness: do not add, omit, or embellish information. Keep every number, date, unit, quotation and proper noun.
   The English title must translate the Korean `title` field only: never add names or details from the body to it.
   Consistency: use one English rendering for the same name throughout the article, title included. This covers
   awards, prizes, events and programmes as well as organizations.
2. Official names: whenever the glossary below gives an English name for a Korean term AND the term refers to
   Sogang University's own unit, use that English name EXACTLY (same wording and capitalization). Never paraphrase it.
   If the same words refer to another institution's unit or are used generically (for example "전국 25개 법학전문대학원"
   = law schools nationwide, "서울대학교 법과대학", "동 대학원" referring to another university), translate them naturally
   in lowercase and do NOT apply Sogang's official name.
3. Not decided by you: list in flagged_terms (with tentative_en copied exactly as it appears in your text) every
   organization/unit name whose official English name is NOT established. In these cases do not invent an official
   name: use a plain literal translation and flag it.
   (a) glossary entries marked "미확정" (ambiguous), when the term refers to Sogang University's own unit;
   (b) names of Sogang University's own units (department, college, school, center, institute, office, team,
       committee, program) that are NOT in the glossary. The glossary is the only authority for Sogang's units, so
       always flag these;
   (c) names of OTHER organizations (universities, companies, agencies, associations, journals, committees) ONLY IF
       you are not confident of their established official English name. Names you know well (for example Seoul
       National University, UC Berkeley, the Constitutional Court of Korea) are translated normally and NOT flagged.
   Do NOT flag: people, degrees, job titles or roles (for example 대의원 = delegate), places, events, titles of
   publications, or generic words.
4. {NAME_STYLE}
5. Dates: render like "Tuesday, November 17" when a weekday is given. Keep the year as in the source.
6. Inline HTML: segments may contain <strong>, <em>, <a href>, <br>, <sup>, <sub>. Keep these tags around the
   corresponding words, never change href values, never translate URLs/e-mail addresses, never add other tags.
7. Segment ids must be returned unchanged, and every segment must be returned.
8. Photo captions are short noun phrases without a final period; "(좌측부터)" → "(From left)".
9. Alumni notation: "(경영 76)" = department and admission year → "(Business Administration '76)"; "MBA 31기" =
   the 31st cohort (a sequence number, NOT a year) → "31st MBA cohort", never "Class of '31".
10. Tone: clear, formal university-news English.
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
    "\n11. In `changes`, give one short note in Korean per segment you changed (what you fixed and why).")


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
            f"still apply, fix tentative_en to match your final wording, and add any you find).\n"
            f"Last step: compare `title.en` with your corrected segments. Every award, event or name that appears in "
            f"both must be worded identically. If you changed such wording in a segment, change the title too.\n\n"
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
