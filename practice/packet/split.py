"""Split a multi-round docx into per-round docx bytes.

A docx produced by the Yale-style template holds every round of a division
back-to-back, with each round introduced by a `Heading 1` paragraph like
`Advanced — Preliminary Round One`.  We walk the body elements, locate every
heading, and emit one docx per slice by cloning the source bytes and deleting
the body paragraphs/tables outside the slice range.

Working at the XML level preserves all original formatting (italics, bold,
numbered lists, answer-line indentation) that the downstream parser relies on
to tell preludes apart from tossups and detect answer lines.
"""
from __future__ import annotations

import io
import re
from typing import Optional

from docx import Document
from docx.oxml.ns import qn


def _heading_text(p_el) -> Optional[str]:
    """Return the trimmed text of a <w:p> when it's a Heading paragraph,
    else None.  'Heading' matches any Heading <n> style so an unusual
    template still splits on its section titles."""
    pPr = p_el.find(qn("w:pPr"))
    if pPr is None:
        return None
    pstyle = pPr.find(qn("w:pStyle"))
    if pstyle is None:
        return None
    style = pstyle.get(qn("w:val")) or ""
    if not style.lower().startswith("heading"):
        return None
    text = "".join(t.text or "" for t in p_el.iter(qn("w:t"))).strip()
    return text or None


def split_docx_by_headings(data: bytes) -> list[dict]:
    """Return [{"heading": str, "data": bytes}, ...] — one per heading
    boundary.  Returns [] when no headings are found so callers can
    fall back to single-round behavior."""
    doc = Document(io.BytesIO(data))
    body = doc.element.body
    block_children = [c for c in body if c.tag in (qn("w:p"), qn("w:tbl"))]

    boundaries: list[tuple[int, str]] = []
    for i, c in enumerate(block_children):
        if c.tag != qn("w:p"):
            continue
        heading = _heading_text(c)
        if heading:
            boundaries.append((i, heading))
    if not boundaries:
        return []

    ranges: list[tuple[str, int, int]] = []
    for idx, (start, label) in enumerate(boundaries):
        end = boundaries[idx + 1][0] if idx + 1 < len(boundaries) else len(block_children)
        ranges.append((label, start, end))

    out: list[dict] = []
    for label, start, end in ranges:
        # Open a fresh copy of the source so each slice gets its own
        # XML tree.  Deleting elements from a shared tree would cross-
        # contaminate subsequent slices.
        new_doc = Document(io.BytesIO(data))
        new_body = new_doc.element.body
        new_block_children = [c for c in new_body if c.tag in (qn("w:p"), qn("w:tbl"))]
        keep = set(range(start, end))
        for i, c in enumerate(new_block_children):
            if i not in keep:
                new_body.remove(c)
        buf = io.BytesIO()
        new_doc.save(buf)
        out.append({"heading": label, "data": buf.getvalue()})
    return out


# Em-dash / en-dash only on purpose: a plain hyphen inside a division name
# (e.g. "Novice-A") would otherwise false-split "Novice-A — Round 1".
_DIV_LABEL_RE = re.compile(r"^\s*(?P<div>[^—–]+?)\s*[—–]\s*(?P<lbl>.+?)\s*$")


def parse_heading(heading: str) -> tuple[Optional[str], str]:
    """'Advanced — Preliminary Round One' → ('Advanced', 'Preliminary Round
    One').  When no em/en-dash separator is present, the whole heading
    becomes the round label and the division is left for the host to
    fill in."""
    m = _DIV_LABEL_RE.match(heading)
    if not m:
        return None, heading.strip()
    div = m.group("div").strip() or None
    lbl = m.group("lbl").strip() or heading.strip()
    return div, lbl


_WORD_NUMS = {
    "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10",
    "eleven": "11", "twelve": "12",
}
_ROUND_N_RE = re.compile(r"\bround\s+(?P<n>\d+|[a-z]+)\b", re.IGNORECASE)
_FINAL_RE = re.compile(r"\bfinals?\b", re.IGNORECASE)
_BARE_NUM_RE = re.compile(r"^\s*(\d+)\s*$")


def infer_round_number(label: str) -> Optional[str]:
    """Normalize a round label to the string stored in
    `tournament_rounds.round_number`.  Prelim rounds end up as the digit
    ('1'/'2'/…); knockout rounds use the same text the packet picker
    writes ('Semifinals' / 'Finals'; see routes/director._STAGE_FIELD).
    Returns None when nothing matches so the host can type a value in
    themselves rather than seeing a bogus guess.

      "Preliminary Round One"   → "1"
      "Round 2"                 → "2"
      "round three"             → "3"
      "Semifinals" / "Semis"    → "Semifinals"
      "Finals" / "Final"        → "Finals"
      "Championship Round"      → "Championship"
    """
    s = (label or "").strip().lower()
    if not s:
        return None
    # Order matters: "Semifinals" contains "final" so the semi check wins.
    if "semi" in s:
        return "Semifinals"
    if _FINAL_RE.search(s):
        return "Finals"
    if "championship" in s:
        return "Championship"
    m = _ROUND_N_RE.search(s)
    if m:
        n = m.group("n")
        return n if n.isdigit() else _WORD_NUMS.get(n)
    m = _BARE_NUM_RE.match(s)
    if m:
        return m.group(1)
    return None
