"""Turn a question's stored HTML into words for the moderator screen and the editor.

Word positions match `packet.prelude_html.html_to_word_tokens` (split on whitespace,
<br> counts as a break), which is what the packet's `preamble` and `mute` indices
point into. Each word keeps its bold / italic / underline formatting.
"""
from __future__ import annotations

import html as _html
import re
from html.parser import HTMLParser

_WS = re.compile(r"\s")


class _Runs(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.runs = []          # (text, b, i, u); a <br> is the text "\n"
        self.b = self.i = self.u = 0

    def handle_starttag(self, tag, attrs):
        tag = tag.lower()
        if tag == "br":
            self.runs.append(("\n", False, False, False))
        elif tag in ("b", "i", "u"):
            setattr(self, tag, getattr(self, tag) + 1)

    def handle_startendtag(self, tag, attrs):
        if tag.lower() == "br":
            self.runs.append(("\n", False, False, False))

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in ("b", "i", "u") and getattr(self, tag) > 0:
            setattr(self, tag, getattr(self, tag) - 1)

    def handle_data(self, data):
        if data:
            self.runs.append((data, self.b > 0, self.i > 0, self.u > 0))


def _run_html(text, b, i, u):
    s = _html.escape(text, quote=False)
    if u:
        s = f"<u>{s}</u>"
    if i:
        s = f"<i>{s}</i>"
    if b:
        s = f"<b>{s}</b>"
    return s


def words(html: str) -> list[dict]:
    """[{"html": formatted word, "text": plain word, "br": True if a line break comes before it}]"""
    if not html:
        return []
    p = _Runs()
    p.feed(html)
    p.close()
    out, cur_html, cur_text, cur_runs = [], [], [], []
    pending_br = False

    def flush():
        nonlocal cur_html, cur_text, cur_runs, pending_br
        if cur_text:
            out.append({"html": "".join(cur_html), "text": "".join(cur_text), "br": pending_br and bool(out), "runs": cur_runs})
            pending_br = False
        cur_html, cur_text, cur_runs = [], [], []

    for text, b, i, u in p.runs:
        if text == "\n":
            flush()
            pending_br = True
            continue
        piece = []
        for ch in text:
            if _WS.match(ch):
                if piece:
                    cur_html.append(_run_html("".join(piece), b, i, u))
                    cur_text.append("".join(piece))
                    cur_runs.append(("".join(piece), b, i, u))
                    piece = []
                flush()
            else:
                piece.append(ch)
        if piece:
            cur_html.append(_run_html("".join(piece), b, i, u))
            cur_text.append("".join(piece))
            cur_runs.append(("".join(piece), b, i, u))
    flush()
    return out


def _slice_html(runs, lo, hi):
    """Characters lo..hi of a word, formatting kept."""
    parts, pos = [], 0
    for t, b, i, u in runs:
        a, z = max(lo, pos), min(hi, pos + len(t))
        if a < z:
            parts.append(_run_html(t[a - pos:z - pos], b, i, u))
        pos += len(t)
    return "".join(parts)


def units(tossup) -> tuple[list[dict], int]:
    """The toss-up's words cut into buzz points, as janus defines them.

    Returns ([{"br", "text", "pieces": [{"html", "unit"}]}], number of buzz points). `unit` is the
    0-based buzz point a piece belongs to, or None for words players can't buzz on (setup text before
    the start, skipped words). Joined words ("groups") share one buzz point; a split word ("splits")
    gives one buzz point per piece; a stand-alone mark ("—", "…") goes with the word before it."""
    ws = words(tossup.html)
    pre = tossup.preamble or 0
    mute = set(tossup.mute or [])
    groups = {g[0]: g[1] for g in (tossup.groups or []) if len(g) == 2 and g[1] >= g[0]}
    splits = {int(k): sorted(v) for k, v in (tossup.splits or {}).items() if str(k).isdigit()}
    out = [{"br": w["br"], "text": w["text"], "pieces": []} for w in ws]
    n = 0
    last_end = None                      # word index the latest buzz point ended on
    i = 0
    while i < len(ws):
        w = ws[i]
        if i < pre:
            out[i]["pieces"].append({"html": w["html"], "unit": None})
            i += 1
            continue
        if n and last_end == i - 1 and not any(c.isalnum() for c in w["text"]):
            out[i]["pieces"].append({"html": w["html"], "unit": n - 1})
            last_end = i
            i += 1
            continue
        if i in groups:
            end = min(groups[i], len(ws) - 1)
            for k in range(i, end + 1):
                out[k]["pieces"].append({"html": ws[k]["html"], "unit": n})
            n += 1
            last_end = end
            i = end + 1
            continue
        if i in mute:
            out[i]["pieces"].append({"html": w["html"], "unit": None})
            i += 1
            continue
        cuts = [o for o in splits.get(i, []) if 0 < o < len(w["text"])]
        edges = [0] + cuts + [len(w["text"])]
        for a, z in zip(edges, edges[1:]):
            out[i]["pieces"].append({"html": _slice_html(w["runs"], a, z) if cuts else w["html"], "unit": n})
            n += 1
        last_end = i
        i += 1
    return out, n


def runs_html(runs) -> str:
    """An answerline (list of Run) as formatted HTML."""
    parts = []
    for r in runs or []:
        t = r.t if hasattr(r, "t") else r.get("t", "")
        b = r.b if hasattr(r, "b") else r.get("b", False)
        i = r.i if hasattr(r, "i") else r.get("i", False)
        u = r.u if hasattr(r, "u") else r.get("u", False)
        if t:
            parts.append(_run_html(t, b, i, u))
    return "".join(parts)
