"""Reading question lists (pasted from a spreadsheet or a CSV file) and saving them.

Columns, in this order, or in any order with a header row naming them:
    question | answer | level | type
level is novice / intermediate / advanced (nov / int / adv also work),
type is main or tiebreaker (tb also works). An optional "week" column overrides
the week chosen on the page. Old files in the form
    "question","answer",difficulty,week,series
also work as they are.
"""
import csv
import io
import re

DIFFICULTIES = ("novice", "intermediate", "advanced")
_LEVEL_ALIASES = {"nov": "novice", "n": "novice", "beginner": "novice",
                  "int": "intermediate", "inter": "intermediate", "i": "intermediate",
                  "adv": "advanced", "a": "advanced"}
_SERIES_ALIASES = {"main": "main", "m": "main", "regular": "main", "question": "main",
                   "tiebreaker": "tiebreaker", "tiebreak": "tiebreaker", "tie": "tiebreaker",
                   "tb": "tiebreaker", "t": "tiebreaker", "tie-breaker": "tiebreaker",
                   "tie breaker": "tiebreaker"}
_HEADER_NAMES = {
    "question": "question", "questions": "question",
    "answer": "answer", "answers": "answer", "answerline": "answer",
    "level": "difficulty", "difficulty": "difficulty",
    "week": "week",
    "type": "series", "series": "series", "kind": "series",
}


def _level(value):
    v = value.strip().lower()
    return v if v in DIFFICULTIES else _LEVEL_ALIASES.get(v)


def _series(value):
    return _SERIES_ALIASES.get(value.strip().lower())


def parse_questions(text, default_week=None):
    """Return (rows, problems). Each row is a dict with question, answer,
    difficulty, week, series. problems is a list of human-readable strings."""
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
    header = [c.strip().lower() for c in table[0]] if table else []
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
        elif len(cells) >= 5:   # old format: question, answer, difficulty, week, series
            rec = dict(zip(("question", "answer", "difficulty", "week", "series"), cells[:5]))
        elif len(cells) == 4:
            rec = dict(zip(("question", "answer", "difficulty", "series"), cells))
        else:
            problems.append(f"Row {line_no}: expected question, answer, level, type — found {len(cells)} column(s).")
            continue

        question, answer = rec.get("question", ""), rec.get("answer", "")
        difficulty = _level(rec.get("difficulty", ""))
        series = _series(rec.get("series", "") or "main")
        week_text = rec.get("week", "").strip()
        week = int(week_text) if week_text.isdigit() else default_week

        label = f"Row {line_no}"
        if not question:
            problems.append(f"{label}: the question is empty.")
        elif not answer:
            problems.append(f"{label}: the answer is empty.")
        elif not difficulty:
            problems.append(f"{label}: level '{rec.get('difficulty', '')}' should be novice, intermediate or advanced.")
        elif not series:
            problems.append(f"{label}: type '{rec.get('series', '')}' should be main or tiebreaker.")
        elif week_text and not week_text.isdigit():
            problems.append(f"{label}: week '{week_text}' isn't a number.")
        elif not week or week < 1:
            problems.append(f"{label}: no week given.")
        elif len(question) > 2000 or len(answer) > 300:
            problems.append(f"{label}: the question or answer is too long.")
        else:
            rows.append({"question": re.sub(r"\s+", " ", question), "answer": answer.strip(),
                         "difficulty": difficulty, "week": week, "series": series})
    return rows, problems


def summarize(rows):
    """{(week, difficulty): {"main": n, "tiebreaker": n}}"""
    out = {}
    for r in rows:
        out.setdefault((r["week"], r["difficulty"]), {"main": 0, "tiebreaker": 0})[r["series"]] += 1
    return out


def save_questions(conn, rows, replace=False):
    """Insert rows in one transaction. With replace=True, first delete what's already
    loaded for each (week, level) being added."""
    with conn:
        if replace:
            for week, difficulty in summarize(rows):
                conn.execute("DELETE FROM questions WHERE week = ? AND LOWER(difficulty) = ?", (week, difficulty))
        conn.executemany(
            "INSERT INTO questions (question, answer, difficulty, week, series) VALUES (?, ?, ?, ?, ?)",
            [(r["question"], r["answer"], r["difficulty"], r["week"], r["series"]) for r in rows])
