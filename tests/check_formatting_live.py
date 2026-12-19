"""Every saved answer line, formatted several ways: plain player answers must be judged exactly as before.
    python3.10 tests/check_formatting_live.py quiz.db
"""
import os
import re
import sqlite3
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from answer_check import expand_optional, is_correct  # noqa: E402


def variants(line):
    yield "***" + line + "***"                                              # all bold italic
    yield " ".join("**" + w + "**" for w in line.split(" "))                # every word bold
    yield line.replace("(", "(*").replace(")", "*)")                        # optional parts italic
    def italic_options(m):                                                  # each {a/b} option italic
        sep = "//" if "//" in m.group(1) else "/"
        return "{" + sep.join("*" + p.strip() + "*" for p in m.group(1).split(sep)) + "}"
    yield re.sub(r"\{([^}]*)\}", italic_options, line)
    yield line.upper()


def typed(line):
    """Plain answers a player might give: every reading, then reversed, shortened and misspelled ones."""
    out = set()
    for r in expand_optional(line):
        words = r.split()
        out |= {r, " ".join(reversed(words)), " ".join(words[:-1]), r.title()}
        out |= {r[:k] + r[k + 1:] for k in range(0, len(r), 3)}            # a letter missing
        out |= {r[:k] + "e" + r[k + 1:] for k in range(1, len(r), 4)}      # a letter changed
    return {t for t in out if t.strip()}


lines = [r[0] for r in sqlite3.connect(sys.argv[1]).execute("SELECT DISTINCT answer FROM questions")]
checked = differ = 0
for line in lines:
    answers = typed(line)
    for v in variants(line):
        for a in answers:
            for strict in (False, True):
                checked += 1
                if is_correct(a, v, strict) != is_correct(a, line, strict):
                    differ += 1
                    if differ <= 20:
                        print(f"DIFFERENT: {line!r} as {v!r}, typed {a!r}, strict={strict}")
print(f"{len(lines)} answer lines, {checked} checks, {differ} different")
