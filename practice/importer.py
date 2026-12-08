"""Read uploaded round files (.docx or .pdf) into parsed rounds.

One file can hold one round or a whole tournament. A file is split into rounds:
  1. for .docx, at Heading paragraphs ("Advanced — Preliminary Round One"), janus's splitter;
  2. otherwise wherever the toss-up numbering starts again at 1. The short lines just before
     that "1." (the round's title, like "Novice — Round 3") go with the new round.

PDFs have no styles, so their text is rebuilt line by line: bold / italic from the font name,
underline from the thin lines drawn under words, right-aligned answerlines from where each line
sits on the page. That feeds the same janus parser the .docx files go through.
"""
from __future__ import annotations

import io
import re
from collections import Counter

from .packet.parser import (BONUS_RE, SCORE_RE, TOSSUP_RE, _clean, _merge_runs, _Para,
                            _parse_paragraphs, _read_paragraphs)
from .packet.split import split_docx_by_headings

MAX_ROUNDS = 40


class ReadError(ValueError):
    """The file couldn't be read; the message is shown to the person."""


# ───────────── PDF → paragraphs ─────────────
_INVISIBLE = re.compile("[\u200b\u200c\u200d\u2060\ufeff\u00ad]")


def _style(fontname: str) -> tuple[bool, bool]:
    name = (fontname or "").split("+")[-1].lower()
    bold = any(k in name for k in ("bold", "black", "heavy", "semibold", "demi"))
    italic = any(k in name for k in ("italic", "oblique")) or bool(re.search(r"[-,](it|i|bi|boldit)(mt)?$", name))
    return bold, italic


def _underlines(page):
    segs = []
    for o in list(page.lines) + list(page.rects):
        h = abs(o["bottom"] - o["top"])
        if h <= 1.6 and (o["x1"] - o["x0"]) > 2:
            segs.append((o["x0"], o["x1"], (o["top"] + o["bottom"]) / 2))
    return segs


def _is_underlined(w, segs):
    width = w["x1"] - w["x0"]
    for x0, x1, y in segs:
        overlap = min(x1, w["x1"]) - max(x0, w["x0"])
        if overlap >= 0.6 * width and w["bottom"] - 2.5 <= y <= w["bottom"] + 3.5:
            return True
    return False


def _page_lines(page):
    """[{x0, x1, top, bottom, size, runs}] for one page, top to bottom."""
    words = page.extract_words(extra_attrs=["fontname", "size"], x_tolerance=1.5, y_tolerance=2.5,
                               keep_blank_chars=False, use_text_flow=False)
    segs = _underlines(page)
    for w in words:            # zero-width spaces and soft hyphens (Google Docs PDFs are full of them)
        w["text"] = _INVISIBLE.sub("", w["text"])
    words = [w for w in words if w["text"].strip()]
    words.sort(key=lambda w: (round(w["top"], 1), w["x0"]))
    lines = []
    for w in words:
        if lines and abs(w["top"] - lines[-1]["top"]) <= max(2.0, 0.45 * w["size"]):
            lines[-1]["words"].append(w)
        else:
            lines.append({"top": w["top"], "words": [w]})
    pieces = []
    for ln in lines:
        ws = sorted(ln["words"], key=lambda w: w["x0"])
        start = 0
        for k in range(1, len(ws)):
            if ws[k]["x0"] - ws[k - 1]["x1"] > 3 * ws[k]["size"]:      # a tab: an answer set on the question's line
                pieces.append(ws[start:k])
                start = k
        pieces.append(ws[start:])
    out = []
    for ws in pieces:
        runs, prev = [], None
        for w in ws:
            b, i = _style(w.get("fontname", ""))
            u = _is_underlined(w, segs)
            gap = (w["x0"] - prev["x1"]) if prev else 0
            if prev is not None and gap > 0.12 * w["size"]:      # a real space, not a font change mid-word
                last = runs[-1]                          # a space inside a bold / italic / underlined phrase keeps the style
                runs.append({"t": " ", "b": last["b"] and b, "i": last["i"] and i, "u": last["u"] and u})
            runs.append({"t": w["text"], "b": b, "i": i, "u": u})
            prev = w
        out.append({
            "x0": ws[0]["x0"], "x1": ws[-1]["x1"], "top": min(w["top"] for w in ws),
            "bottom": max(w["bottom"] for w in ws), "size": max(w["size"] for w in ws),
            "runs": _merge_runs(runs),
        })
    return out


def _text(runs):
    return "".join(r["t"] for r in runs)


def _mostly_caps(t: str) -> bool:
    letters = [c for c in t if c.isalpha()]
    return len(letters) >= 3 and sum(c.isupper() for c in letters) >= 0.8 * len(letters)


def _pdf_paragraphs(data: bytes) -> list[_Para]:
    try:
        import pdfplumber
    except ImportError as e:                     # pragma: no cover - only if the server lacks it
        raise ReadError("PDF reading isn't installed on the server yet (pdfplumber).") from e
    try:
        pdf = pdfplumber.open(io.BytesIO(data))
    except Exception as e:
        raise ReadError("That file couldn't be opened as a PDF.") from e
    with pdf:
        pages = []
        for page in pdf.pages:
            pages.append((page.width, page.height, _page_lines(page)))
    if not any(lines for _, _, lines in pages):
        raise ReadError("That PDF has no text in it (it may be a scan). Upload the Word file instead, or a PDF saved from Word or Google Docs.")

    # running headers / footers / page numbers: the same text (numbers ignored) at the very top, or at the
    # very bottom, of three or more pages ("Novice — Preliminary Round One" under every page of that round).
    # Top and bottom are counted apart, so a round's title at the top of its first page is kept.
    def key(ln):
        return re.sub(r"\d+", "#", _text(ln["runs"]).strip().lower())

    def band(ln, h):
        return "top" if ln["top"] < 0.08 * h else "bottom" if ln["bottom"] > 0.92 * h else None
    edge = Counter()
    for w, h, lines in pages:
        for ln in lines:
            b = band(ln, h)
            if b:
                edge[(b, key(ln))] += 1

    def is_furniture(ln, h):
        b = band(ln, h)
        t = _text(ln["runs"]).strip()
        return b is not None and (edge[(b, key(ln))] >= 3 or re.fullmatch(r"(page\s*)?\d+(\s*(of|/)\s*\d+)?", t, re.I))

    all_lines = [(ln, w, h) for w, h, lines in pages for ln in lines if not is_furniture(ln, h)]
    xs0 = sorted(ln["x0"] for ln, _, _ in all_lines)
    xs1 = sorted(ln["x1"] for ln, _, _ in all_lines)
    left = xs0[len(xs0) // 20]
    right = xs1[-1 - len(xs1) // 20]
    width = max(1.0, right - left)

    def is_right(ln):
        return ln["x1"] >= right - 0.06 * width and ln["x0"] > left + max(0.2 * width, 60)

    def starts_block(t):
        return bool(TOSSUP_RE.match(t) or BONUS_RE.match(t) or SCORE_RE.search(t))

    paras: list[_Para] = []
    cur, prev = None, None
    for ln, w, h in all_lines:
        t = _text(ln["runs"]).strip()
        r = is_right(ln)
        full = prev is not None and prev["x1"] >= right - 0.06 * width
        answerish = cur is not None and _mostly_caps(_text(cur["runs"]))
        new = (cur is None or starts_block(t)
               or (r != cur["right"] and not (full and answerish))
               or ln["top"] < prev["top"]                               # new page
               or (_mostly_caps(t) and re.search(r"[?.:!”\"’)\]]$", _text(prev["runs"]).strip())
                   and not _mostly_caps(_text(cur["runs"])))                   # an answerline after a question
               or ln["top"] - prev["bottom"] > 0.9 * ln["size"]          # blank line between
               or (not cur["right"] and prev["x1"] < right - 0.15 * width))  # last line stopped short
        if new:
            if cur:
                paras.append(_Para(_clean(cur["runs"]), cur["right"], False))
            cur = {"runs": list(ln["runs"]), "right": r}
        else:
            last = cur["runs"][-1]["t"] if cur["runs"] else ""
            joiner = "" if last.endswith("-") and t[:1].islower() and len(last) > 2 else " "
            cur["right"] = cur["right"] or r
            cur["runs"] = cur["runs"] + ([{"t": joiner, "b": False, "i": False, "u": False}] if joiner else []) + ln["runs"]
        prev = ln
    if cur:
        paras.append(_Para(_clean(cur["runs"]), cur["right"], False))
    return [p for p in paras if not p.empty]


# ───────────── splitting a file into rounds ─────────────
def _is_question_start(p: _Para) -> bool:
    return bool(TOSSUP_RE.match(p.text) or BONUS_RE.match(p.text))


def _header_start(paras: list[_Para], i: int, floor: int) -> int:
    """Index where the title block of the round starting at paras[i] ("1. ...") begins.
    Walks back over short title-like lines ("2019 PRINCETON CERTAMEN", "ADVANCED", "ROUND TWO"),
    stopping at the previous round's last answerline (a line right after a question or bonus)
    or at a bracketed note ("[Do not accept ...]")."""
    j = i
    while j - 1 > floor and i - j < 5:
        p = paras[j - 1]
        t = p.text.strip()
        if not t or len(t) > 90 or p.right or _is_question_start(p) or t[0] in "([{" or t.endswith("?"):
            break
        if j - 2 >= 0 and (_is_question_start(paras[j - 2]) or paras[j - 2].text.strip().endswith("?")):
            break                                  # p answers the question before it
        j -= 1
    return j


def split_by_numbering(paras: list[_Para]) -> list[list[_Para]]:
    """Start a new round wherever toss-up numbering goes back to 1: after at least 3 questions, or
    after fewer when a title line ("Extra Questions", "ROUND TWO") sits right before the new 1."""
    starts = []
    top = 0
    for i, p in enumerate(paras):
        m = TOSSUP_RE.match(p.text)
        if not m or p.right or not m.group(1):
            continue
        n = int(m.group(1))
        if n == 1 and top >= 1:
            h = _header_start(paras, i, starts[-1] if starts else 0)
            if top >= 3 or h < i:              # after a short section only if a title line comes first
                starts.append(h)
                top = 0
        top = max(top, n)
    if not starts:
        return [paras]
    bounds = [0] + starts + [len(paras)]
    return [paras[a:b] for a, b in zip(bounds, bounds[1:]) if paras[a:b]]


def _header_lines(ps: list[_Para]) -> list[str]:
    out = []
    for p in ps:
        if _is_question_start(p):
            break
        t = " ".join(p.text.split())
        if t and len(t) <= 90:
            out.append(t)
    return out[-4:]


def _nice(t: str) -> str:
    """ALL-CAPS words in a title read better in title case ("ADVANCED" -> "Advanced"); numbers stay."""
    return " ".join(w.title() if w.isupper() and len(w) > 1 and not re.fullmatch(r"[IVXL]+", w) else w for w in t.split())


_ROUNDISH = re.compile(r"\b(round|rd|prelim\w*|semi\w*|finals?|tie-?breakers?|extra|replacements?|novice|intermediate|"
                       r"advanced|upper|lower|level|division|div)\b", re.I)


def _titles(groups: list[list[_Para]]):
    """(event name or "", [title per round]).

    A round's title is the run of round-like lines at the end of its title block ("ADVANCED" /
    "ROUND ONE", or "Novice — Preliminary Round One"); credits such as "Edited by: ..." are skipped.
    The event is the first line of the first block when it isn't round-like ("Princeton Certamen 2025"),
    or a first line repeated above several rounds ("2019 PRINCETON CERTAMEN")."""
    heads = [_header_lines(g) for g in groups]
    firsts = Counter(h[0] for h in heads if len(h) >= 2)
    event = next((t for t, n in firsts.most_common(1) if n >= 2), "")
    if not event and len(groups) > 1 and heads and len(heads[0]) >= 2 and not _ROUNDISH.search(heads[0][0]):
        event = heads[0][0]
    titles = []
    for h in heads:
        tail = []
        for line in reversed(h):
            if not _ROUNDISH.search(line) or line == event:
                break
            tail.insert(0, line)
        if not tail:
            rest = [x for x in h if x != event]
            tail = rest[-1:]
        titles.append(" — ".join(_nice(x) for x in tail))
    return _nice(event), titles


def _questions(packet):
    return sum(1 for it in packet.items if it.kind == "question")


def read_rounds(data: bytes, filename: str) -> list[tuple[str, object]]:
    """[(title, Packet)] for every round found in one uploaded file, in order.
    read_rounds.event holds the event name found at the top of the rounds, if any."""
    return read_file(data, filename)[1]


def read_file(data: bytes, filename: str):
    """(event name or "", [(title, Packet)]) for one uploaded file."""
    name = filename.lower()
    stem = re.sub(r"\.(docx|pdf)$", "", filename.rsplit("/", 1)[-1], flags=re.I).strip()
    if name.endswith(".docx"):
        if data[:2] != b"PK":
            raise ReadError("That file isn't a real .docx (it may be an old .doc). Open it in Word and save it as .docx.")
        try:
            slices = split_docx_by_headings(data)
        except Exception:
            slices = []
        if len(slices) >= 2:
            groups = []
            for s in slices:
                ps = _read_paragraphs(io.BytesIO(s["data"]))
                groups.extend(split_by_numbering(ps))
        else:
            try:
                groups = split_by_numbering(_read_paragraphs(io.BytesIO(data)))
            except Exception as e:
                raise ReadError("That file couldn't be read as a Word document.") from e
    elif name.endswith(".pdf"):
        groups = split_by_numbering(_pdf_paragraphs(data))
    else:
        raise ReadError("Only Word (.docx) and PDF files can be read.")

    event, titles = _titles(groups)
    out = []
    for ps, head in zip(groups, titles):
        packet = _parse_paragraphs(ps, title_hint="")
        if not _questions(packet):
            continue
        title = head or " ".join((packet.title or "").split())
        if not title or TOSSUP_RE.match(title):
            title = stem if len(groups) == 1 else f"{stem} – round {len(out) + 1}"
        packet.title = title[:80]
        out.append((packet.title, packet))
    if len(out) > MAX_ROUNDS:
        raise ReadError(f"That file seems to hold {len(out)} rounds; {MAX_ROUNDS} is the most one upload can take.")
    return event[:80], out
