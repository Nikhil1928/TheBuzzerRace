from __future__ import annotations

import io
import re
import secrets
from dataclasses import dataclass, field
from typing import Iterable, Optional

from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_UNDERLINE
from docx.table import Table
from docx.text.paragraph import Paragraph

from .models import Bonus, Item, Packet, ParseNote, Prelude, Run, TossUp
from .prelude_html import sanitize_prelude_html, words_to_html


# "R2." (the replacement for round 2) counts as question 2; "S.<tab>" (semis) as question 90
TOSSUP_RE = re.compile(r"^\s*(?:TU\s*)?(?:R?(\d{1,3})|S(?=[.:)]\s))\s*[.:)](?!\d)\s*", re.I)
BONUS_RE = re.compile(
    r"^\s*B(?:ONUS)?\s*(\d)\s*(?:(?:&|\+|and|,|/)\s*B?\s*(\d))?\s*[:.)]\s*", re.I
)
SCORE_RE = re.compile(r"score\s*check", re.I)

# A line that is only a subject name ("HISTORY", "Category: Mythology (5)") labels
# the questions under it, which is how replacement documents are laid out.
_CATEGORY_WORDS = {
    "Language": {"language", "latin", "grammar", "vocab", "vocabulary", "languages", "lang"},
    "Mythology": {"mythology", "myth", "myths"},
    "Literature": {"literature", "lit"},
    "History": {"history", "histories"},
    "Culture/Geo/Misc.": {"culture", "cultural", "geo", "geography", "misc", "miscellaneous", "life", "civilization"},
}
_CATEGORY_FILLER = {"category", "section", "questions", "question", "replacement", "replacements", "and", "roman", "the", "of", "latin", "tossups", "bonuses", "prelims", "prelim", "semis", "semi", "finals", "final", "novice", "intermediate", "advanced"}


def category_header(text: str) -> Optional[str]:
    """The category a header line names, or None if the line is anything else."""
    t = re.sub(r"\([^)]*\)", " ", text or "")
    words = re.findall(r"[a-z]+", t.lower())
    if not words or len(text or "") > 60:
        return None
    hits = {cat for cat, names in _CATEGORY_WORDS.items() if any(w in names for w in words)}
    rest = [w for w in words if w not in _CATEGORY_FILLER and not any(w in names for names in _CATEGORY_WORDS.values())]
    # "Latin" alone is a filler word for other headers ("Latin Literature"), so it only counts for Language when nothing else matched
    if len(hits) > 1:
        hits.discard("Language")
    if len(hits) != 1 or rest:
        return None
    return hits.pop()

_LEAD = r"^[\s\[\(\*_]*"
PREAMBLE_PATTERNS = [re.compile(p, re.I) for p in [
    _LEAD + r"notes?\s+(to|for)\s+(the\s+)?(players?|moderators?|readers?|teams?|contestants?)\b",
    _LEAD + r"notes?\s*[:,\-–—]",
    _LEAD + r"(please\s+)?(listen|attend|pay\s+attention)\b.*\b(following|passage|text|poem|line|story)\b",
    _LEAD + r"(there\s+(is|will\s+be)|this\s+(question|toss-?up)\s+(has|contains|includes))\s+(an?\s+)?(extra|additional|bonus|final)\s+clue",
    _LEAD + r"(feel\s+free\s+to\s+wait|you\s+may\s+(wait|hold))",
    _LEAD + r"(i|we)\s+(will|shall|'ll)\s+(read|repeat|say)\s+(the\s+)?(following|passage|question|text|sentence)",
    _LEAD + r"(players?|teams?)\s+(should|may|must|can|will|are\s+to|are\s+asked\s+to)\b.*\b(wait|listen|hear|answer\s+in)\b",
    _LEAD + r"(the\s+)?question\s+(will\s+)?(follow|begin)s?\b",
]]

ABBREVIATIONS = {
    "b.c", "a.d", "b.c.e", "c.e", "mt", "mts", "st", "dr", "mr", "mrs", "ms", "e.g", "i.e",
    "vs", "cf", "ca", "viz", "etc", "no", "nos", "vol", "ch", "fl", "r", "ed", "trans",
    "lit", "pl", "sg", "esp", "gen", "col", "capt", "lt", "sgt", "jr", "sr", "u.s", "u.k",
}


def _uid() -> str:
    return secrets.token_urlsafe(6)


def _run(t: str, b: bool = False, i: bool = False, u: bool = False) -> dict:
    return {"t": t, "b": bool(b), "i": bool(i), "u": bool(u)}


def _runs_text(runs: list[dict]) -> str:
    return "".join(r["t"] for r in runs)


def _merge_runs(runs: list[dict]) -> list[dict]:
    out: list[dict] = []
    for r in runs:
        if not r["t"]:
            continue
        if out and (out[-1]["b"], out[-1]["i"], out[-1]["u"]) == (r["b"], r["i"], r["u"]):
            out[-1] = dict(out[-1], t=out[-1]["t"] + r["t"])
        else:
            out.append(dict(r))
    return out


def _slice_runs(runs: list[dict], a: int, b: int) -> list[dict]:
    out, pos = [], 0
    for r in runs:
        n = len(r["t"])
        lo, hi = max(a, pos), min(b, pos + n)
        if lo < hi:
            out.append(dict(r, t=r["t"][lo - pos:hi - pos]))
        pos += n
    return out


def _has_alnum(s: str) -> bool:
    return any(c.isalnum() for c in s)


def _tokenize_breaks(runs: list[dict]) -> tuple[list[list[dict]], set[int]]:
    raw: list[tuple[list[dict], bool]] = []
    cur: list[dict] = []
    cur_break = False
    pending_break = False
    for r in runs:
        for part in re.split(r"(\s+)", r["t"]):
            if part == "":
                continue
            if part.isspace():
                if cur:
                    raw.append((cur, cur_break))
                    cur, cur_break = [], False
                if "\n" in part:
                    pending_break = True
            else:
                if not cur:
                    cur_break, pending_break = pending_break, False
                cur.append(dict(r, t=part))
    if cur:
        raw.append((cur, cur_break))

    merged: list[list[dict]] = []
    breaks: set[int] = set()
    pending: list[list[dict]] = []
    pending_brk = False
    for w, b in raw:
        text = _runs_text(w)
        if _has_alnum(text):
            if pending:
                lead: list[dict] = []
                for p in pending:
                    lead += p + [_run(" ")]
                w = lead + w
                b = b or pending_brk
                pending, pending_brk = [], False
            merged.append(w)
            if b:
                breaks.add(len(merged) - 1)
        elif merged:
            merged[-1] = merged[-1] + [_run(" ")] + w
        else:
            pending.append(w)
            pending_brk = pending_brk or b
    for p in pending:
        merged.append(p)
    breaks.discard(0)
    return [_merge_runs(w) for w in merged], breaks


@dataclass
class _Para:
    runs: list[dict]
    right: bool
    numbered: bool
    segs: list[list[dict]] = field(default_factory=list)
    lead_tabs: int = 0
    text: str = ""
    empty: bool = False
    all_italic: bool = False

    def __post_init__(self):
        if not self.segs:
            self.segs = [self.runs]
        self.text = _runs_text(self.runs)
        self.empty = not self.text.strip()
        letters = [r for r in self.runs if r["t"].strip()]
        self.all_italic = bool(letters) and all(r["i"] for r in letters)


def _style_chain(style):
    while style is not None:
        yield style
        style = style.base_style


def _effective(run_, para, attr: str) -> bool:
    val = getattr(run_, attr)
    if attr == "underline":
        if val is not None:
            return val is not False and val != WD_UNDERLINE.NONE
    elif val is not None:
        return bool(val)
    for style in list(_style_chain(run_.style)) + list(_style_chain(para.style)):
        f = style.font
        v = getattr(f, attr, None)
        if v is not None:
            if attr == "underline":
                return v is not False and v != WD_UNDERLINE.NONE
            return bool(v)
    return False


def _alignment(para):
    if para.alignment is not None:
        return para.alignment
    for style in _style_chain(para.style):
        a = style.paragraph_format.alignment
        if a is not None:
            return a
    return None


def _para_runs(p) -> list[dict]:
    items = []
    for item in p.iter_inner_content():
        if hasattr(item, "runs") and not hasattr(item, "bold"):
            items.extend(item.runs)
        else:
            items.append(item)
    out = []
    for r in items:
        text = r.text
        if not text:
            continue
        out.append(_run(
            text,
            _effective(r, p, "bold"),
            _effective(r, p, "italic"),
            _effective(r, p, "underline"),
        ))
    return out


def _clean(runs: list[dict]) -> list[dict]:
    cleaned = []
    for r in runs:
        t = re.sub(r"[ \t\r   ]+", " ", r["t"])
        t = re.sub(r" ?\n[ \n]*", "\n", t)
        cleaned.append(dict(r, t=t))
    cleaned = _merge_runs(cleaned)
    while cleaned:
        stripped = cleaned[0]["t"].lstrip()
        if stripped:
            cleaned[0] = dict(cleaned[0], t=stripped)
            break
        cleaned.pop(0)
    while cleaned:
        stripped = cleaned[-1]["t"].rstrip()
        if stripped:
            cleaned[-1] = dict(cleaned[-1], t=stripped)
            break
        cleaned.pop()
    return _merge_runs(cleaned)


def _split_at_tabs(raw_runs: list[dict]) -> list[list[dict]]:
    pieces: list[list[dict]] = []
    cur: list[dict] = []
    for r in raw_runs:
        for part in re.split(r"(\t+)", r["t"]):
            if part == "":
                continue
            if part.strip("\t") == "":
                if cur:
                    pieces.append(cur)
                cur = []
            else:
                cur.append(dict(r, t=part))
    if cur:
        pieces.append(cur)
    out = [_clean(pc) for pc in pieces]
    return [pc for pc in out if _runs_text(pc).strip()]


def _read_paragraphs(path_or_file) -> list[_Para]:
    doc = Document(path_or_file)
    paras: list[_Para] = []

    def handle(p):
        raw_runs = _para_runs(p)
        raw_text = "".join(r["t"] for r in raw_runs)
        lead_tabs = len(raw_text) - len(raw_text.lstrip("\t"))
        faked_right = bool(re.match(r"^(\t{2,}|\s{12,})", raw_text)) and raw_text.strip() != ""
        right = _alignment(p) == WD_ALIGN_PARAGRAPH.RIGHT or faked_right
        numbered = p._p.pPr is not None and p._p.pPr.numPr is not None
        paras.append(_Para(_clean(raw_runs), right, numbered, _split_at_tabs(raw_runs), lead_tabs))

    for block in doc.iter_inner_content():
        if isinstance(block, Paragraph):
            handle(block)
        elif isinstance(block, Table):
            for row in block.rows:
                seen = set()
                for cell in row.cells:
                    if id(cell._tc) in seen:
                        continue
                    seen.add(id(cell._tc))
                    for p in cell.paragraphs:
                        handle(p)
    return paras


def _strip_prefix(runs: list[dict], nchars: int) -> list[dict]:
    out: list[dict] = []
    left = nchars
    for r in runs:
        if left >= len(r["t"]):
            left -= len(r["t"])
            continue
        out.append(dict(r, t=r["t"][left:]))
        left = 0
    return _clean(out)


def _split_runs(runs: list[dict], idx: int) -> tuple[list[dict], list[dict]]:
    before, after, pos = [], [], 0
    for r in runs:
        n = len(r["t"])
        if pos + n <= idx:
            before.append(r)
        elif pos >= idx:
            after.append(r)
        else:
            k = idx - pos
            before.append(dict(r, t=r["t"][:k]))
            after.append(dict(r, t=r["t"][k:]))
        pos += n
    return _clean(before), _clean(after)


def _join_runs(a: list[dict], b: list[dict], sep: str = " ") -> list[dict]:
    if not a:
        return b
    if not b:
        return a
    return _merge_runs(a + [_run(sep)] + b)


_LOWER_CONNECTORS = {"and", "or"}


def _is_uppercase_answer(text: str) -> bool:
    t = re.sub(r"\[[^\]]*\]", " ", text)
    t = re.sub(r"\([^)]*\)", lambda m: m.group(0).upper(), t)
    words = re.findall(r"[^\W\d_]+", t)
    words = [w for w in words if w.lower() not in _LOWER_CONNECTORS]
    return bool(words) and not any(c.islower() for w in words for c in w)


def _looks_like_answerline(p: _Para) -> bool:
    if p.empty:
        return False
    if re.match(r"^\s*(?:answer|ans)\s*:", p.text, re.I):
        return True
    if TOSSUP_RE.match(p.text) and re.match(r"^\s*(?:TU\s*)?\d+\s*[.:)]\s+\S", p.text):
        return False
    if BONUS_RE.match(p.text):
        return False
    return p.right or _is_uppercase_answer(p.text)


def _split_inline_answer(p: _Para, label_end: int) -> Optional[tuple[list[dict], list[dict]]]:
    segs = list(p.segs)
    if len(segs) < 2:
        return None
    label = p.text[:label_end].strip()
    if _runs_text(segs[0]).strip() == label:
        segs = segs[1:]
    else:
        segs[0] = _strip_prefix(segs[0], len(_runs_text(segs[0])) - len(_runs_text(segs[0]).lstrip()) + len(label))
    segs = [sg for sg in segs if _runs_text(sg).strip()]
    for k in range(1, len(segs)):
        ans = segs[k]
        for more in segs[k + 1:]:
            ans = _join_runs(ans, more)
        if _is_uppercase_answer(_runs_text(ans)):
            lbl = re.match(r"^\s*(?:answer|ans)\s*:\s*", _runs_text(ans), re.I)
            if lbl:
                ans = _strip_prefix(ans, lbl.end())
            text = segs[0]
            for more in segs[1:k]:
                text = _join_runs(text, more)
            return text, ans
    return None


_SEPARATE_LINE = re.compile(r"^\s*(?:\[|\(\s*(?:prompt|accept|do not|don.t|anti|reject|also|or|and)\b)", re.I)


def _sentence_end(word_text: str, colon: bool = True) -> bool:
    t = word_text.rstrip("\"'”’)]*_")
    if not t or t[-1] not in ".?!:":
        return False
    if t[-1] == ":" and not colon:
        return False
    core = t.rstrip(".?!:").lower()
    if t[-1] == ".":
        if core in ABBREVIATIONS:
            return False
        if re.fullmatch(r"(?:[a-z]\.)*[a-z]", core):
            return False
    return True


_LISTEN_ANY = re.compile(
    r"\blisten\b.*\b(following|passage|excerpt|text|poem|selection|reading|story)\b|\bwhich\s+(i|we)\s+will\s+read\b",
    re.I,
)


def _find_preamble(words: list[list[dict]], breaks: Iterable[int] = frozenset()) -> int:
    breaks = frozenset(breaks)
    pos, n = 0, len(words)
    first_break = min((b for b in breaks if b > 0), default=None)
    if first_break is not None and _LISTEN_ANY.search(" ".join(_runs_text(w) for w in words[:first_break])):
        return first_break
    while pos < n:
        head = " ".join(_runs_text(w) for w in words[pos:pos + 6])
        colon_ends = not (PREAMBLE_PATTERNS[0].search(head) or PREAMBLE_PATTERNS[1].search(head))
        end = pos
        while end < n and not _sentence_end(_runs_text(words[end]), colon_ends) and (end + 1) not in breaks:
            end += 1
        end = min(end, n - 1)
        sent = words[pos:end + 1]
        text = " ".join(_runs_text(w) for w in sent)
        flat = [r for w in sent for r in w if r["t"].strip()]
        italic = bool(flat) and all(r["i"] for r in flat)
        if end == n - 1 and pos == 0:
            return 0
        if italic or any(pat.search(text) for pat in PREAMBLE_PATTERNS):
            pos = end + 1
            continue
        break
    return pos if pos < n else 0


_LISTEN = PREAMBLE_PATTERNS[2]


def _detect_passage(words: list[list[dict]], pre: int, breaks: Iterable[int] = frozenset()) -> int:
    breaks = frozenset(breaks)
    if pre <= 0:
        return 0
    setup = " ".join(_runs_text(w) for w in words[:pre])
    if not (_LISTEN.search(setup) or _LISTEN_ANY.search(setup)):
        return 0
    n = len(words)
    q_end = next((i for i in range(pre, n) if _runs_text(words[i]).rstrip("\"'”’)]*_").endswith("?")), None)
    if q_end is None:
        return 0
    brk = [b for b in breaks if pre < b <= q_end]
    if brk:
        return max(brk) - pre
    pos = pre
    while pos < n:
        end = pos
        while end < n and not _sentence_end(_runs_text(words[end])):
            end += 1
        end = min(end, n - 1)
        if end >= q_end:
            return pos - pre if pos - pre < n - pre else 0
        pos = end + 1
    return 0


_CUE_RE = re.compile(r"^[\[\(\*_]*REPEAT[\]\)\*_.,;:!]*$")
_LEAD_IN_RE = re.compile(r"^question[:\-–—]$", re.I)


def _lead_in_len(words: list[list[dict]], start: int) -> int:
    if start >= len(words):
        return 0
    t0 = _runs_text(words[start]).lower()
    t1 = _runs_text(words[start + 1]).lower() if start + 1 < len(words) else ""
    if _LEAD_IN_RE.match(t0):
        return 1
    if t0 in ("the", "this") and _LEAD_IN_RE.match(t1):
        return 2
    return 0


def _find_lead_in(words: list[list[dict]], breaks: set[int], after: int):
    for i in range(max(after, 1), len(words)):
        n = _lead_in_len(words, i)
        if not n:
            continue
        prev = _runs_text(words[i - 1])
        if i in breaks or _sentence_end(prev) or _CUE_RE.match(prev):
            return i, n
    return None


def _clip(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0] + "…"


def _runs_to_words(runs: list[dict]) -> list[list[dict]]:
    """Convert a flat run list into list[Word] where each Word is list[Run] (dicts)."""
    words, _ = _tokenize_breaks(runs)
    return words


def _dicts_to_runs(runs: list[dict]) -> list[Run]:
    return [Run(**r) for r in runs]


def _dicts_to_words(runs: list[dict]) -> list[list[Run]]:
    words, _ = _tokenize_breaks(runs)
    return [[Run(**r) for r in w] for w in words]


def _dicts_to_words_and_breaks(runs: list[dict]) -> tuple[list[list[Run]], list[int]]:
    """Like _dicts_to_words but also returns the sorted list of word
    indices whose rendering should be preceded by a hard line break
    (as captured from `<w:br/>` elements during paragraph reading)."""
    words, breaks = _tokenize_breaks(runs)
    return (
        [[Run(**r) for r in w] for w in words],
        sorted(breaks),
    )


def parse_docx(data: bytes, title_hint: str = "", category_headers: bool = False) -> Packet:
    """`category_headers` is for replacement documents: any short line that sits
    right before a numbered question is a header naming the category of the
    questions under it, whatever it says (not only the five standard subjects)."""
    paras = _read_paragraphs(io.BytesIO(data))
    return _parse_paragraphs(paras, title_hint, category_headers)


def _header_name(text: str) -> str:
    """A header line as a category name: the standard subject it names, else the line cleaned up."""
    canon = category_header(text)
    if canon:
        stage = re.search(r"\b(prelims?|semis?|finals?)\b", text or "", re.I)
        if stage:
            return f"{stage.group(1).title()} {canon}"
        return canon
    t = re.sub(r"\([^)]*\)", " ", text or "")
    t = re.sub(r"^\s*(?:category|section|subject)\s*[:\-\u2013\u2014]\s*", "", t, flags=re.I)
    t = " ".join(t.strip(" :-\u2013\u2014*_#.").split())
    if t and t.isupper():
        t = t.title()
    return t


def _parse_paragraphs(paras: list[_Para], title_hint: str = "", category_headers: bool = False) -> Packet:
    items_raw: list[dict] = []
    frontmatter_raw: list[list[dict]] = []
    notes_raw: list[dict] = []
    title = ""

    state = {
        "q": None,
        "block": None,
        "last_num": None,
        "pending_pre": [],
        "saw_blank": False,
        "category": None,
    }
    tab_split: list[tuple[Optional[dict], str]] = []

    def note(uid: Optional[str], where: str, msg: str):
        notes_raw.append({"id": _uid(), "uid": uid, "where": where, "msg": msg})

    def where_of(q, b=None):
        w = f"Q{q['number']}" if q and q["number"] is not None else "Q?"
        if b is not None:
            w += f" {b['label']}"
        return w

    def flush_prelude():
        """Emit any accumulated pre-tossup paragraphs as a standalone
        prelude item.  Keeps italicized lead-ins ("Listen to the
        following…") out of the next tossup's buzzable text — the
        host can edit/move/delete the prelude independently."""
        if not state["pending_pre"]:
            return
        prelude_item = {
            "uid": _uid(),
            "kind": "prelude",
            # Each pending_pre entry is one paragraph's runs.
            "prelude_text": list(state["pending_pre"]),
        }
        items_raw.append(prelude_item)
        state["pending_pre"] = []

    def new_question(number: Optional[int], runs: list[dict]):
        q = {
            "uid": _uid(), "kind": "question", "number": number,
            "tossup": {"text": [], "preamble": 0, "answer": None, "_has_answer": False},
            "bonuses": [],
            "category": state["category"],
        }
        flush_prelude()
        q["tossup"]["text"] = runs
        items_raw.append(q)
        state["q"] = q
        state["block"] = q["tossup"]
        state["last_num"] = number
        return q

    def close_block():
        blk = state["block"]
        if blk is None:
            return
        if blk.get("answer") is None and blk.get("text"):
            text = _runs_text(blk["text"])
            qpos = text.rfind("?")
            if 0 <= qpos < len(text) - 1:
                tail = text[qpos + 1:]
                if tail.strip() and _is_uppercase_answer(tail):
                    before, after = _split_runs(blk["text"], qpos + 1)
                    blk["text"], blk["answer"] = before, after
                    q = state["q"]
                    label = "toss-up" if blk is q["tossup"] else blk.get("label", "bonus")
                    note((blk.get("uid") or q["uid"]),
                         where_of(q, None if blk is q["tossup"] else blk),
                         f"The answerline for this {label} was on the same line as the question; it was split off automatically.")
        blk.pop("_has_answer", None)

    def attach_answer(blk, p: _Para):
        m_lbl = re.match(r"^\s*(?:answer|ans)\s*:\s*", p.text, re.I)
        if m_lbl:
            p = _Para(_strip_prefix(p.runs, m_lbl.end()), p.right, p.numbered, [], p.lead_tabs)
        if blk.get("answer") is None:
            blk["answer"] = p.runs
        else:
            wrapped = p.lead_tabs >= 1 and not _SEPARATE_LINE.match(p.text)
            blk["answer"] = _join_runs(blk["answer"], p.runs, " " if wrapped else "\n")
        blk["_has_answer"] = True

    def ends_paragraph(runs: list[dict]) -> bool:
        words = _runs_text(runs).split()
        if not words:
            return False
        last = words[-1]
        return _sentence_end(last) or bool(_CUE_RE.match(last))

    def starts_question(q_para: _Para) -> bool:
        return bool(TOSSUP_RE.match(q_para.text)) or (q_para.numbered and not q_para.right and not _looks_like_answerline(q_para))

    def next_is_question(i: int) -> bool:
        for nxt in paras[i + 1:]:
            if nxt.empty:
                continue
            return starts_question(nxt)
        return False

    for idx, p in enumerate(paras):
        if p.empty:
            state["saw_blank"] = True
            continue
        saw_blank, state["saw_blank"] = state["saw_blank"], False

        cat = None
        if not (TOSSUP_RE.match(p.text) or BONUS_RE.match(p.text) or p.right):
            cat = _header_name(p.text) if category_header(p.text) else None
            blk0 = state["block"]
            # an answerline comes while the question above still lacks one; a header
            # comes once that question is complete and the next numbered one follows
            waiting_for_answer = blk0 is not None and blk0.get("answer") is None and not blk0.get("_has_answer")
            if (not cat and category_headers and not waiting_for_answer and not p.numbered
                    and len(p.text.strip()) <= 80 and "?" not in p.text and next_is_question(idx)):
                cat = _header_name(p.text) or None
        if cat:
            close_block()
            state["category"] = cat
            state["block"] = None
            continue

        if SCORE_RE.search(p.text) and len(p.text) < 60 and not TOSSUP_RE.match(p.text):
            close_block()
            label = re.sub(r"[\*\[\]_]", "", p.text).strip().upper() or "SCORE CHECK"
            items_raw.append({"uid": _uid(), "kind": "score_check", "label": label})
            state["block"] = None
            continue

        m = BONUS_RE.match(p.text)
        if m:
            close_block()
            n1, n2 = m.group(1), m.group(2)
            label = f"B{n1}&{n2}" if n2 else f"B{n1}"
            runs = _strip_prefix(p.runs, m.end())
            inline = _split_inline_answer(p, m.end())
            if inline:
                runs = inline[0]
                tab_split.append((state["q"], label))
            if state["q"] is None:
                q = new_question(None, [])
                note(q["uid"], "Q?",
                     f"A bonus ({label}) appeared before any toss-up; an empty toss-up was created for it.")
            bonus = {
                "uid": _uid(), "label": label, "text": runs,
                "answer": inline[1] if inline else None, "_has_answer": bool(inline),
            }
            state["q"]["bonuses"].append(bonus)
            state["block"] = bonus
            continue

        m = TOSSUP_RE.match(p.text)
        if m and not p.right:
            close_block()
            runs = _strip_prefix(p.runs, m.end())
            inline = _split_inline_answer(p, m.end())
            if inline:
                runs = inline[0]
            q = new_question(int(m.group(1)) if m.group(1) else 90, runs)
            if inline:
                q["tossup"]["answer"] = inline[1]
                q["tossup"]["_has_answer"] = True
                tab_split.append((q, "toss-up"))
            continue

        if p.numbered and not p.right and not _looks_like_answerline(p):
            close_block()
            number = (state["last_num"] or 0) + 1
            q = new_question(number, p.runs)
            note(q["uid"], where_of(q),
                 "This toss-up used automatic list numbering; its number was inferred.")
            continue

        blk = state["block"]
        if blk is None:
            if state["q"] is None:
                if not title:
                    title = p.text.strip()
                elif p.all_italic or any(pat.search(p.text) for pat in PREAMBLE_PATTERNS[:2]):
                    state["pending_pre"].append(p.runs)
                else:
                    frontmatter_raw.append(p.runs)
            else:
                state["pending_pre"].append(p.runs)
            continue

        if blk.get("answer") is None and not blk.get("_has_answer"):
            if _looks_like_answerline(p):
                attach_answer(blk, p)
            else:
                sep = "\n" if (saw_blank or ends_paragraph(blk["text"])) else " "
                blk["text"] = _join_runs(blk["text"], p.runs, sep)
        else:
            if _looks_like_answerline(p) or p.right:
                attach_answer(blk, p)
            elif p.text.lstrip().startswith("["):
                attach_answer(blk, p)
            else:
                q = state["q"]
                note((blk.get("uid") or q["uid"]),
                     where_of(q, None if blk is q["tossup"] else blk),
                     f"Unclassified text after the answerline was appended to it: “{p.text[:60]}”.")
                attach_answer(blk, p)

    close_block()
    flush_prelude()
    if tab_split:
        first = tab_split[0][0]
        note(first["uid"] if first else None, "Whole packet",
             f"This file puts each answerline on the same line as its question, after a tab. "
             f"{len(tab_split)} answerlines were split off automatically; a tab-indented line right after an "
             "answerline was treated as a continuation of it.")

    for it in items_raw:
        if it["kind"] != "question":
            continue
        tu = it["tossup"]
        tu.pop("_has_answer", None)
        words, breaks = _tokenize_breaks(tu["text"])
        setup = _find_preamble(words, breaks)
        psg = _detect_passage(words, setup, breaks)
        start = setup + psg
        lead = _find_lead_in(words, breaks, setup + psg)
        if lead is not None:
            psg = lead[0] - setup
            start = lead[0]
        start += _lead_in_len(words, start)
        start = min(start, max(0, len(words) - 1))
        tu["setup"] = setup
        tu["passage"] = min(psg, start - setup)
        tu["preamble"] = start
        tu["mute"] = []
        tu["groups"] = []
        tu["splits"] = {}
        if start:
            before = " ".join(_runs_text(w) for w in words[:start])
            first = _runs_text(words[start])
            note(it["uid"], f"Q{it['number']}",
                 f"Buzz point 0 covers the question number and the first {start} words "
                 f"(up to “…{_clip(before[-40:], 40).lstrip(chr(0x2026))}”). "
                 f"Buzz point 1 is “{first}”. "
                 "Drag the buzz-start slider in the editor if that is wrong.")
        for b in it["bonuses"]:
            b.pop("_has_answer", None)

    items: list[Item] = []
    for it in items_raw:
        if it["kind"] == "score_check":
            items.append(Item(
                uid=it["uid"], kind="score_check", label=it.get("label"),
            ))
            continue
        if it["kind"] == "prelude":
            # Flatten paragraph-level runs into an HTML string with
            # inline b/i/u tags and <br> between paragraphs.  The host
            # editor treats this as native contentEditable content.
            parts: list[str] = []
            for p_i, para_runs in enumerate(it.get("prelude_text", [])):
                if p_i > 0:
                    parts.append("<br>")
                for r in para_runs:
                    text = (r.get("t") or "")
                    text = (
                        text.replace("&", "&amp;")
                        .replace("<", "&lt;")
                        .replace(">", "&gt;")
                    )
                    if not text:
                        continue
                    if r.get("b"):
                        text = f"<b>{text}</b>"
                    if r.get("i"):
                        text = f"<i>{text}</i>"
                    if r.get("u"):
                        text = f"<u>{text}</u>"
                    parts.append(text)
            html = sanitize_prelude_html("".join(parts))
            items.append(Item(
                uid=it["uid"], kind="prelude",
                prelude=Prelude(html=html),
            ))
            continue
        tu = it["tossup"]
        tu_words, tu_breaks = _dicts_to_words_and_breaks(tu["text"])
        tossup = TossUp(
            html=words_to_html(tu_words, tu_breaks),
            answer=_dicts_to_runs(tu["answer"] or []),
            preamble=tu.get("preamble", 0),
            setup=tu.get("setup", 0),
            passage=tu.get("passage", 0),
            mute=list(tu.get("mute", [])),
            groups=[list(g) for g in tu.get("groups", [])],
            splits={str(k): list(v) for k, v in (tu.get("splits") or {}).items()},
        )
        bonuses: list[Bonus] = []
        for b in it["bonuses"]:
            b_words, b_breaks = _dicts_to_words_and_breaks(b["text"])
            bonuses.append(Bonus(
                uid=b["uid"], label=b["label"],
                html=words_to_html(b_words, b_breaks),
                answer=_dicts_to_runs(b["answer"] or []),
            ))
        items.append(Item(
            uid=it["uid"], kind="question", number=it["number"],
            category=it.get("category"), tossup=tossup, bonuses=bonuses,
        ))

    frontmatter = [_dicts_to_runs(r) for r in frontmatter_raw]
    parse_notes = [ParseNote(**n) for n in notes_raw]
    final_title = title or title_hint
    return Packet(
        title=final_title,
        frontmatter=frontmatter,
        items=items,
        parse_notes=parse_notes,
    )
