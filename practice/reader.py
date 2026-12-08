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
    out, cur_html, cur_text = [], [], []
    pending_br = False

    def flush():
        nonlocal cur_html, cur_text, pending_br
        if cur_text:
            out.append({"html": "".join(cur_html), "text": "".join(cur_text), "br": pending_br and bool(out)})
            pending_br = False
        cur_html, cur_text = [], []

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
                    piece = []
                flush()
            else:
                piece.append(ch)
        if piece:
            cur_html.append(_run_html("".join(piece), b, i, u))
            cur_text.append("".join(piece))
    flush()
    return out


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
