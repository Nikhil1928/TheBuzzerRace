from __future__ import annotations

import re
from typing import Optional

from .models import Bonus, Item, LintFinding, Packet, Run, TossUp
from .prelude_html import html_to_runs, html_to_word_count


MAX_TU_WORDS = 40
MACRON_RE = re.compile(r"[āēīōūȳĀĒĪŌŪȲ]")
PRAENOMEN_RE = re.compile(
    r"(?<![.\w])(?:C|L|M|Q|P|T|A|D|N|K|Cn|Gn|Ti|Tib|Sex|Ap|App|Mam|Sp|Ser|Man|Op)\.\s+(?=[A-Z])"
)
BARE_ABBR_RE = re.compile(r"\b(?:BCE|BC|CE)\b|\d\s*AD\b|\bAD\s*\d|\bcentury\s+AD\b")
ROMAN_BOOK_RE = re.compile(r"\b[Bb]ooks?\s+(?:[IVXL]+)\b")
SPELLED_BOOK_RE = re.compile(
    r"\b[Bb]ooks?\s+(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)\b",
    re.I,
)
QUOTE_PUNCT_RE = re.compile(r"[”\"][.,]")
TITLES = [
    "Aeneid", "Georgics", "Eclogues", "Metamorphoses", "Iliad", "Odyssey", "Argonautica", "Satyricon",
    "Pharsalia", "Thebaid", "Fasti", "Amores", "Heroides", "Tristia", "Ars Amatoria", "Annals",
    "Histories", "Germania", "Agricola", "Theogony", "Works and Days", "Oresteia", "Medea",
    "Bacchae", "Odes", "Epodes", "Satires", "Metamorphosis", "Golden Ass", "Natural History",
]
TITLE_RE = re.compile(r"\b(" + "|".join(re.escape(t) for t in TITLES) + r")\b")
AMBIGUOUS_TITLES = {"Medea", "Annals", "Histories", "Odes", "Satires", "Fasti", "Amores"}


def _runs_text_flat(runs: list[Run]) -> str:
    return "".join(r.t for r in runs)


def _words_to_flat_runs(words: list[list[Run]]) -> list[Run]:
    out: list[Run] = []
    for i, w in enumerate(words):
        if i > 0:
            out.append(Run(t=" "))
        out.extend(w)
    return out


def _runs_for_first_n_words(runs: list[Run], n: int) -> list[Run]:
    """Return the slice of runs that cover the first `n` whitespace-
    separated words of the flat text.  Used by preamble-italic check
    against runs derived from an HTML blob — walks the flat text
    char-by-char until `n` word boundaries have been emitted."""
    if n <= 0:
        return []
    out: list[Run] = []
    words_seen = 0
    in_word = False
    for r in runs:
        text = r.t
        if not text:
            continue
        start = 0
        i = 0
        while i < len(text):
            is_space = text[i].isspace()
            if not in_word and not is_space:
                in_word = True
            elif in_word and is_space:
                in_word = False
                words_seen += 1
                if words_seen >= n:
                    # Emit everything up to and including this char.
                    out.append(Run(
                        t=text[start:i + 1],
                        b=r.b, i=r.i, u=r.u,
                    ))
                    return out
            i += 1
        out.append(Run(t=text[start:], b=r.b, i=r.i, u=r.u))
    return out


def _text_of_words(words: list[list[Run]]) -> str:
    return _runs_text_flat(_words_to_flat_runs(words))


def _span_flags(runs: list[Run], start: int, end: int) -> tuple[bool, bool]:
    pos, bold, ital, seen = 0, True, True, False
    for r in runs:
        n = len(r.t)
        lo, hi = max(start, pos), min(end, pos + n)
        # spaces between words don't count: formatting is kept per word, so the space inside
        # "Ars Amatoria" is plain even when both words are italic
        if lo < hi and r.t[lo - pos:hi - pos].strip():
            seen = True
            bold &= r.b
            ital &= r.i
        pos += n
    return (bold and seen, ital and seen)


def _word_span(text: str, pos: int) -> tuple[int, int]:
    ws = pos
    while ws > 0 and text[ws - 1].isalpha():
        ws -= 1
    we = pos
    while we < len(text) and text[we].isalpha():
        we += 1
    return ws, we


_GROUP = re.compile(r"\([^()\[\]{}]*\)|\[[^()\[\]{}]*\]|\{[^()\[\]{}]*\}")


def _multiword_single_slash(ans: str):
    """Position of a single "/" that separates alternatives of more than one word, else None.

    Each bracket group is judged on its own: in "(TO / I) {WIN / CONQUER} and (TO / I) LIVE" every
    slash separates single words, so it's fine; "OVID / PUBLIUS OVIDIUS NASO" is not. Moderator notes
    in [square brackets] are skipped."""
    text = ans
    while True:                                   # innermost groups first, each blanked out afterwards
        m = _GROUP.search(text)
        if not m:
            break
        inner = m.group(0)
        if inner[0] != "[":
            pos = _check_level(inner[1:-1], m.start() + 1)
            if pos is not None:
                return pos
        text = text[:m.start()] + "\x00" * len(inner) + text[m.end():]
    return _check_level(text, 0)


def _check_level(seg: str, offset: int):
    """A bracket group joined to a word is part of it ("LEGIŌ(NĒS)" is one word); standing alone it is a
    word of its own ("(GAIUS) MARIUS" is two)."""
    if not re.search(r"(?<!/)/(?!/)", seg):
        return None
    parts = re.split(r"(?<!/)/(?!/)", seg)
    if any(len(re.sub("\x00+", "X", p).split()) > 1 for p in parts):
        return offset + re.search(r"(?<!/)/(?!/)", seg).start()
    return None


def _balanced(s: str) -> bool:
    for a, b in ("()", "[]", "{}"):
        if s.count(a) != s.count(b):
            return False
    return True


def lint_packet(packet: Packet) -> list[LintFinding]:
    issues: list[LintFinding] = []

    def add(
        level: str,
        code: str,
        msg: str,
        uid: Optional[str],
        *,
        target: Optional[str] = None,
        span: Optional[tuple[int, int]] = None,
    ):
        issues.append(
            LintFinding(
                level=level, code=code, msg=msg, uid=uid,
                target=target, span=span,
            )
        )

    last_num: Optional[int] = None
    seen_nums: set[int] = set()
    for it in packet.items:
        if it.kind != "question":
            continue
        uid = it.uid
        num = it.number

        if num is None:
            add("error", "number-missing", "Question has no number.", uid)
        else:
            if num in seen_nums:
                add("error", "number-dup",
                    f"Question number {num} is used more than once.", uid)
            elif last_num is not None and num != last_num + 1:
                add("warn", "number-gap",
                    f"Numbering jumps from {last_num} to {num}.", uid)
            seen_nums.add(num)
            last_num = num

        tu = it.tossup
        if tu is None:
            add("error", "tu-empty", "Toss-up has no text.", uid)
            continue

        word_count = html_to_word_count(tu.html)
        flat_runs = html_to_runs(tu.html)
        if word_count == 0:
            add("error", "tu-empty", "Toss-up has no text.", uid)
        elif tu.preamble >= word_count:
            add("error", "tu-all-preamble",
                "Every word of the toss-up comes before the question starts, so buzz point 1 does not exist.",
                uid)
        if word_count:
            nw = max(0, word_count - tu.preamble)
            if nw > MAX_TU_WORDS:
                add("warn", "tu-long",
                    f"Toss-up is {nw} words long (over {MAX_TU_WORDS}), counting from buzz point 1.",
                    uid)
        setup = tu.setup if tu.setup else tu.preamble
        if setup:
            # Check that the preamble span (first `setup` words) is
            # fully italic.  Walk the flat runs and count chars up to
            # the Nth word boundary, inspecting each run's italic flag.
            pre_runs = _runs_for_first_n_words(flat_runs, setup)
            if pre_runs and not all(r.i for r in pre_runs if r.t.strip()):
                add("info", "preamble-not-italic",
                    "A note to players before the question should be italicized.", uid)
        _check_block(
            add, flat_runs, tu.answer, uid, "toss-up",
            text_target="tossup_text", answer_target="tossup_answer",
        )

        labels = [b.label for b in it.bonuses]
        if not labels:
            add("error", "no-bonus", "Toss-up has no bonuses.", uid)
        elif labels not in (["B1", "B2"], ["B1&2"]):
            if len(set(labels)) != len(labels):
                add("error", "bonus-dup",
                    f"Duplicate bonus labels: {', '.join(labels)}.", uid)
            else:
                add("warn", "bonus-set",
                    f"Unusual bonus set ({', '.join(labels)}); expected B1 and B2, or one B1&2.",
                    uid)
        for b in it.bonuses:
            b_flat = html_to_runs(b.html)
            _check_block(
                add, b_flat, b.answer, b.uid, f"bonus {b.label}",
                text_target="bonus_text", answer_target="bonus_answer",
            )

    if not packet.items:
        add("error", "empty", "No questions were found in this packet.", None)
    return issues


def _check_block(add, text_runs: list[Run], answer_runs: list[Run],
                 uid: Optional[str], kind: str,
                 *, text_target: str, answer_target: str):
    text = _runs_text_flat(text_runs)

    if not text.strip():
        if kind != "toss-up":
            add("error", "empty-text", f"The {kind} has no text.", uid)

    for m in MACRON_RE.finditer(text):
        ws, we = _word_span(text, m.start())
        bold, _ = _span_flags(text_runs, ws, we)
        if not bold:
            add("warn", "latin-not-bold",
                f"Latin word “{text[ws:we]}” has macrons but is not bold.", uid,
                target=text_target, span=(ws, we))
            break
    _check_text_common(add, text_runs, text, uid, target=text_target)

    if not answer_runs or not _runs_text_flat(answer_runs).strip():
        add("error", "no-answer", f"The {kind} has no answerline.", uid)
        return
    ans = _runs_text_flat(answer_runs)
    outside = re.sub(r"\[[^\]]*\]", " ", ans)
    if any(c.islower() for c in re.sub(r"\b(and|or)\b", " ", outside)):
        add("warn", "answer-case",
            "Answerline should be entirely capitalized (except lowercase “and”/“or” and [moderator notes]).",
            uid, target=answer_target)
    m = re.search(r"['’‘]", ans)
    if m:
        add("warn", "answer-apostrophe",
            "Answerlines should not contain apostrophes.", uid,
            target=answer_target, span=(m.start(), m.end()))
    if "&" in ans:
        i = ans.index("&")
        add("warn", "answer-ampersand",
            "Use lowercase “and” instead of “&” in answerlines.", uid,
            target=answer_target, span=(i, i + 1))
    if not _balanced(ans):
        add("warn", "answer-brackets",
            "Unbalanced parentheses/brackets/braces in the answerline.", uid,
            target=answer_target)
    if "//" not in ans:
        bad = _multiword_single_slash(ans)
        if bad is not None:
            add("info", "answer-slash",
                "A single slash separates multi-word answers; the guide asks for a double slash (//) between multi-word answers.",
                uid, target=answer_target, span=(bad, bad + 1))
    for m in re.finditer(r"\[[^\]]*\]", ans):
        for kw in re.finditer(r"PROMPT|REJECT|BY ASKING", m.group(0)):
            s = m.start() + kw.start()
            e = s + len(kw.group(0))
            pos, underlined = 0, True
            for r in answer_runs:
                n = len(r.t)
                lo, hi = max(s, pos), min(e, pos + n)
                if lo < hi and not r.u:
                    underlined = False
                pos += n
            if not underlined:
                add("warn", "prompt-underline",
                    f"“{kw.group(0)}” in a moderator note should be underlined.", uid,
                    target=answer_target, span=(s, e))
                break
    for m in MACRON_RE.finditer(ans):
        ws, we = _word_span(ans, m.start())
        bold, _ = _span_flags(answer_runs, ws, we)
        if not bold:
            add("warn", "latin-not-bold",
                f"Latin answer “{ans[ws:we]}” is not bold.", uid,
                target=answer_target, span=(ws, we))
            break
    m = PRAENOMEN_RE.search(ans)
    if m:
        add("warn", "praenomen-abbr",
            "Praenomen is abbreviated in the answerline; the guide asks for it to be spelled out.",
            uid, target=answer_target, span=(m.start(), m.end()))
    m = BARE_ABBR_RE.search(ans)
    if m:
        add("info", "abbr-periods",
            "Abbreviations should have periods (B.C., A.D.).", uid,
            target=answer_target, span=(m.start(), m.end()))


def _check_text_common(add, runs: list[Run], text: str, uid: Optional[str],
                       *, target: Optional[str] = None):
    m = PRAENOMEN_RE.search(text)
    if m:
        add("warn", "praenomen-abbr",
            "Praenomen is abbreviated; the guide asks for it to be spelled out.", uid,
            target=target, span=(m.start(), m.end()))
    m = BARE_ABBR_RE.search(text)
    if m:
        add("warn", "abbr-periods",
            "Abbreviations should have periods (B.C., A.D.).", uid,
            target=target, span=(m.start(), m.end()))
    m = ROMAN_BOOK_RE.search(text) or SPELLED_BOOK_RE.search(text)
    if m:
        add("warn", "book-numeral",
            "Book numbers should be Arabic numerals (Book 6).", uid,
            target=target, span=(m.start(), m.end()))
    m = QUOTE_PUNCT_RE.search(text)
    if m:
        add("warn", "quote-punct",
            "Commas and periods go inside quotation marks (American style).", uid,
            target=target, span=(m.start(), m.end()))
    if '"' in text:
        i = text.index('"')
        add("info", "straight-quotes",
            "Straight quotation marks found; curly quotes (“ ”) are expected.", uid,
            target=target, span=(i, i + 1))
    if "  " in text:
        i = text.index("  ")
        add("info", "double-space", "Double space in the text.", uid,
            target=target, span=(i, i + 2))
    for m in TITLE_RE.finditer(text):
        if m.group(1) in AMBIGUOUS_TITLES:
            continue
        # a capitalized word right before it makes it a person's name ("Julius Agricola"), not the book
        before = re.search(r"([A-Za-zÀ-ž]+)\.?\s+$", text[:m.start()])
        if before and before.group(1)[0].isupper() and not re.search(r"[.?!:]\s*$", text[:before.start()] or ".") \
                and before.group(1) not in ("The", "In", "His", "Her", "Their", "Its", "Of", "Book", "Books"):
            continue
        _, ital = _span_flags(runs, m.start(), m.end())
        if not ital:
            add("warn", "title-italic",
                f"Literary work “{m.group(1)}” should be italicized.", uid,
                target=target, span=(m.start(), m.end()))
            break
