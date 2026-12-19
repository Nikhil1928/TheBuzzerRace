"""Reading question lists (pasted from a spreadsheet or a CSV file) and saving them.

Columns, in this order, or in any order with a header row naming them:
    question | answer | level | type | category | strict
level     novice / intermediate / advanced (nov / int / adv also work)
type      main        in the full round (10 per level)
          tiebreaker  in the full round's tiebreakers (5 per level)
          extra       only in its category round
          Leave type out and it counts as main.
category  mythology / history / language / literature (myth / hist / lang / lit)
          Optional for main and tiebreaker questions: it also puts the question
          in that category's 5-question round (where a tiebreaker is just a
          normal question). Required for extra. Literature is advanced only.
strict    Optional. "strict" means the answer must be spelled exactly (no typos); blank means
          small vowel slips and alike-sounding consonants (c/k, f/ph) are forgiven.
An optional "week" column overrides the week chosen on the page. Old files in the form
    "question","answer",difficulty,week,series
also work as they are.
"""
import csv

from answer_check import prompt_problem, strip_marks
import io
import re

DIFFICULTIES = ("novice", "intermediate", "advanced")
CATEGORIES = ("mythology", "history", "language", "literature")
CATEGORIES_BY_DIFFICULTY = {
    "novice": ("mythology", "history", "language"),
    "intermediate": ("mythology", "history", "language"),
    "advanced": ("mythology", "history", "language", "literature"),
}
_CATEGORY_ALIASES = {"myth": "mythology", "mythology": "mythology", "history": "history", "hist": "history",
                     "language": "language", "lang": "language", "grammar": "language",
                     "literature": "literature", "lit": "literature"}
_LEVEL_ALIASES = {"nov": "novice", "n": "novice", "beginner": "novice",
                  "int": "intermediate", "inter": "intermediate", "i": "intermediate",
                  "adv": "advanced", "a": "advanced"}
_SERIES_ALIASES = {"main": "main", "m": "main", "regular": "main", "question": "main",
                   "tiebreaker": "tiebreaker", "tiebreak": "tiebreaker", "tie": "tiebreaker",
                   "tb": "tiebreaker", "t": "tiebreaker", "tie-breaker": "tiebreaker",
                   "tie breaker": "tiebreaker",
                   "extra": "extra", "x": "extra", "category only": "extra", "category-only": "extra"}
_HEADER_NAMES = {
    "question": "question", "questions": "question",
    "answer": "answer", "answers": "answer", "answerline": "answer",
    "level": "difficulty", "difficulty": "difficulty",
    "week": "week",
    "type": "series", "series": "series", "kind": "series",
    "category": "category", "subcategory": "category", "topic": "category",
    "strict": "strict",
}
_STRICT_VALUES = {"strict": 1, "": None}


def _level(value):
    v = value.strip().lower()
    return v if v in DIFFICULTIES else _LEVEL_ALIASES.get(v)


def _series(value):
    return _SERIES_ALIASES.get(value.strip().lower())


def _category(value):
    return _CATEGORY_ALIASES.get(value.strip().lower())


def parse_questions(text, default_week=None):
    """Return (rows, problems). Each row is a dict with question, answer,
    difficulty, week, series, category. problems is a list of human-readable strings."""
    text = (text or "").replace("\r\n", "\n").replace("\r", "\n").strip("\n")
    if text.startswith("﻿"):
        text = text[1:]
    if not text.strip():
        return [], ["Nothing to read. Paste some rows or choose a file."]

    first_line = text.split("\n", 1)[0]
    delimiter = "\t" if "\t" in first_line else ","
    reader = csv.reader(io.StringIO(text), delimiter=delimiter, skipinitialspace=True)
    table = [row for row in reader]

    # Header row?
    columns = None
    header = [strip_marks(c).strip().lower() for c in table[0]] if table else []   # a bold header row is fine
    mapped = [_HEADER_NAMES.get(h) for h in header]
    if "question" in mapped and "answer" in mapped:
        columns = mapped
        body = list(enumerate(table[1:], start=2))
    else:
        body = list(enumerate(table, start=1))

    rows, problems = [], []
    for line_no, row in body:
        cells = [c.strip() for c in row]
        if not any(cells):
            continue
        if columns:
            rec = {name: cells[i] if i < len(cells) else "" for i, name in enumerate(columns) if name}
        elif len(cells) >= 5 and cells[3].isdigit():   # old format: question, answer, difficulty, week, series
            rec = dict(zip(("question", "answer", "difficulty", "week", "series"), cells[:5]))
        elif len(cells) >= 3:
            rec = dict(zip(("question", "answer", "difficulty", "series", "category", "strict"), cells[:6]))
        else:
            problems.append(f"Row {line_no}: expected question, answer, level, type, category — found {len(cells)} column(s).")
            continue

        row, problem = check_row(rec, f"Row {line_no}", default_week)
        if problem:
            problems.append(problem)
        else:
            rows.append(row)
    return rows, problems


def check_row(rec, label="This question", default_week=None):
    """One question's fields (question, answer, difficulty, series, category, week as text) checked
    the same way for a pasted row and an edit. Returns (row, None) or (None, problem)."""
    question, answer = str(rec.get("question") or "").strip(), str(rec.get("answer") or "").strip()
    # Only the question and answer keep italics and bold; a formatted level or type cell is read plainly.
    rec = {k: (v if k in ("question", "answer") or not isinstance(v, str) else strip_marks(v)) for k, v in rec.items()}
    difficulty = _level(str(rec.get("difficulty") or ""))
    series = _series(str(rec.get("series") or "") or "main")
    category_text = str(rec.get("category") or "").strip()
    category = _category(category_text) if category_text else None
    week_text = str(rec.get("week") or "").strip()
    week = int(week_text) if week_text.isdigit() else default_week
    strict_value = rec.get("strict")
    strict_text = "" if strict_value is None else str(strict_value).strip().lower()
    if isinstance(strict_value, bool):           # the viewer's checkbox
        strict_text = "strict" if strict_value else ""

    if not question:
        return None, f"{label}: the question is empty."
    if not answer:
        return None, f"{label}: the answer is empty."
    if not difficulty:
        return None, f"{label}: level '{rec.get('difficulty', '')}' should be novice, intermediate or advanced."
    if not series:
        return None, f"{label}: type '{rec.get('series', '')}' should be main, tiebreaker or extra."
    if category_text and not category:
        return None, f"{label}: category '{category_text}' should be mythology, history, language or literature."
    if category and category not in CATEGORIES_BY_DIFFICULTY[difficulty]:
        return None, f"{label}: {category.capitalize()} is only offered at advanced level."
    if series == "extra" and not category:
        return None, f"{label}: extra questions need a category (they only appear in that category's round)."
    if week_text and not week_text.isdigit():
        return None, f"{label}: week '{week_text}' isn't a number."
    if not week or week < 1:
        return None, f"{label}: no week given."
    if prompt_problem(answer):
        return None, f"{label}: {prompt_problem(answer)}"
    if len(question) > 2000 or len(answer) > 500:
        return None, f"{label}: the question or answer is too long."
    if strict_text not in _STRICT_VALUES:
        return None, f"{label}: the strict column says '{strict_value}'. Write strict, or leave it blank to allow small typos."
    strict = _STRICT_VALUES[strict_text]
    return {"question": re.sub(r"\s+", " ", question), "answer": answer, "difficulty": difficulty,
            "week": week, "series": series, "category": category, "strict": strict}, None



def empty_counts():
    # "total" is the number of questions; a question can count toward both the full round
    # (main/tiebreaker) and a category round, so the other numbers mustn't be added together.
    return {"main": 0, "tiebreaker": 0, "categories": {}, "total": 0}


FULL_MAIN = 10
FULL_TIEBREAKERS = 5
CATEGORY_SIZE = 5


# How long a question can be and still show properly: on a typical phone (about 390x664 of
# usable screen) roughly 60 words fit before the Buzz button is pushed off the bottom.
LONG_QUESTION_WORDS = 60
LONG_QUESTION_CHARS = 360


def length_warnings(rows):
    """Notes (not errors) for questions too long to show properly on a phone.
    Numbers match the # column of the admin preview table."""
    out = []
    for i, r in enumerate(rows, 1):
        text = re.sub(r"[<>]", "", r["question"])
        words, chars = len(text.split()), len(text)
        if words > LONG_QUESTION_WORDS or chars > LONG_QUESTION_CHARS:
            out.append(f"#{i}: {words} word{'' if words == 1 else 's'} ({chars} characters). On a typical phone, questions over "
                       f"{LONG_QUESTION_WORDS} words push the Buzz button below the screen, so players must scroll.")
    return out


def _need(have, want, what):
    """'3 more main questions' / '1 main question too many' / None when exactly right."""
    n = abs(have - want)
    noun = what[:-1] if n == 1 and what.endswith("s") else what
    if have < want:
        return f"{n} more {noun}"
    if have > want:
        return f"{n} {noun} too many"
    return None


def shortfalls(counts, difficulty=None):
    """What a level still needs, counting down. Every part of the week is always listed
    until it's complete: the full round, then each category round offered at that level.
    [] means ready."""
    cats = counts.get("categories") or {}
    out = [_need(counts["main"], FULL_MAIN, "main questions"),
           _need(counts["tiebreaker"], FULL_TIEBREAKERS, "tiebreakers")]
    offered = CATEGORIES_BY_DIFFICULTY.get(difficulty, ())
    for cat in sorted(CATEGORIES):
        n = cats.get(cat, 0)
        if cat in offered or n:
            if n < CATEGORY_SIZE:
                out.append(f"{cat.capitalize()}: {CATEGORY_SIZE - n} more")
            elif n > CATEGORY_SIZE:
                out.append(f"{cat.capitalize()}: {n - CATEGORY_SIZE} too many")
    return [x for x in out if x]


def combine(existing, new, replace=False):
    """Counts after saving `new` on top of `existing` (or instead of it, with replace)."""
    base = empty_counts() if replace else existing
    cats = dict(base.get("categories") or {})
    for k, v in (new.get("categories") or {}).items():
        cats[k] = cats.get(k, 0) + v
    return {"main": base["main"] + new["main"], "tiebreaker": base["tiebreaker"] + new["tiebreaker"], "categories": cats,
            "total": base.get("total", 0) + new.get("total", 0)}


def summarize(rows):
    """{(week, difficulty): {"main": n, "tiebreaker": n, "categories": {category: n}}}
    main/tiebreaker count the full round; categories count each category round."""
    out = {}
    for r in rows:
        c = out.setdefault((r["week"], r["difficulty"]), empty_counts())
        c["total"] += 1
        if r["series"] in ("main", "tiebreaker"):
            c[r["series"]] += 1
        if r.get("category"):
            c["categories"][r["category"]] = c["categories"].get(r["category"], 0) + 1
    return out


def save_questions(conn, rows, replace=False):
    """Insert rows in one transaction. With replace=True, first delete what's already
    loaded for each (week, level) being added."""
    with conn:
        if replace:
            for week, difficulty in summarize(rows):
                conn.execute("DELETE FROM questions WHERE week = ? AND LOWER(difficulty) = ?", (week, difficulty))
        conn.executemany(
            "INSERT INTO questions (question, answer, difficulty, week, series, category, strict) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [(r["question"], r["answer"], r["difficulty"], r["week"], r["series"], r.get("category"), r.get("strict"))
             for r in rows])
