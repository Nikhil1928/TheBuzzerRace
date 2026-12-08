"""Tiny, deliberately-narrow sanitizer for the HTML stored in
Prelude.html.

Allowed tags: `b`, `i`, `u`, `br`.  Attributes are stripped.  Anything
else (scripts, style, arbitrary tags) is dropped — text content inside
an unknown tag is preserved, the tag itself is not.  This is enough
to safely `dangerouslySetInnerHTML` the result in the moderator view
without pulling in a full sanitizer dependency."""
from __future__ import annotations

import re
from html.parser import HTMLParser

_ALLOWED: frozenset[str] = frozenset({"b", "i", "u", "br"})
_VOID: frozenset[str] = frozenset({"br"})

# Block-level tags whose boundaries represent a hard newline in the
# source HTML.  We don't allow them in storage (the whitelist is
# inline-only) but we DO want the newline they imply — so when they
# close, we emit a `<br>` in their place.  Catches browser-inserted
# <div> (Chromium) and <p> (Safari) on Enter, plus anything pasted.
_BLOCKS: frozenset[str] = frozenset({"div", "p", "li", "tr"})


# Tags whose text content must be dropped entirely, not just unwrapped.
_DROP_CONTENT: frozenset[str] = frozenset({"script", "style", "iframe", "object"})


class _Sanitizer(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.out: list[str] = []
        self._block_has_content: list[bool] = []
        self._drop_depth = 0

    def handle_starttag(self, tag: str, attrs) -> None:  # noqa: ANN001
        tag = tag.lower()
        if tag in _DROP_CONTENT:
            self._drop_depth += 1
            return
        if self._drop_depth:
            return
        if tag in _ALLOWED:
            self.out.append(f"<{tag}>")
            if self._block_has_content:
                self._block_has_content[-1] = True
        elif tag in _BLOCKS:
            # If we're already inside content on this line, insert a
            # break before the block starts so it opens on a new line.
            if self.out and not _ends_with_break(self.out):
                self.out.append("<br>")
            self._block_has_content.append(False)

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in _DROP_CONTENT:
            if self._drop_depth > 0:
                self._drop_depth -= 1
            return
        if self._drop_depth:
            return
        if tag in _ALLOWED and tag not in _VOID:
            self.out.append(f"</{tag}>")
        elif tag in _BLOCKS:
            had_content = (
                self._block_has_content.pop() if self._block_has_content else False
            )
            # Trailing <br> only if the block actually contained visible
            # text — avoids a train of empty <br>s from nested wrappers.
            if had_content and not _ends_with_break(self.out):
                self.out.append("<br>")

    def handle_startendtag(self, tag: str, attrs) -> None:  # noqa: ANN001
        tag = tag.lower()
        if tag in _VOID:
            self.out.append(f"<{tag}>")
            if self._block_has_content:
                self._block_has_content[-1] = True

    def handle_data(self, data: str) -> None:
        if self._drop_depth or not data:
            return
        # The browser sometimes emits `\n` whitespace between block
        # elements that have no visible effect; keep real characters
        # but don't let a bare "\n" count as block content.
        encoded = (
            data.replace("&", "&amp;")
            .replace("<", "&lt;")
            .replace(">", "&gt;")
        )
        self.out.append(encoded)
        if data.strip() and self._block_has_content:
            self._block_has_content[-1] = True


def _ends_with_break(parts: list[str]) -> bool:
    for s in reversed(parts):
        if not s.strip():
            continue
        return s.endswith("<br>") or s.endswith("<br/>")
    return False


def sanitize_prelude_html(src: str) -> str:
    """Return `src` with everything outside the allowed tag whitelist
    stripped.  Block elements (`<div>`, `<p>`, `<li>`) collapse to
    `<br>` so newlines survive even when the host paste-wrapped text
    or an older browser inserted a `<div>` on Enter.  Idempotent."""
    if not src:
        return ""
    p = _Sanitizer()
    p.feed(src)
    p.close()
    out = "".join(p.out)
    # Trim a lone trailing <br> so the editor doesn't carry an
    # off-by-one blank line each round-trip.
    for suffix in ("<br>", "<br/>"):
        if out.endswith(suffix):
            out = out[: -len(suffix)]
            break
    return out


_TAG_RE = re.compile(r"<[^>]+>")


def prelude_html_to_text(src: str) -> str:
    """Flatten the HTML string to plain text — `<br>` becomes a
    newline, other tags are dropped, HTML entities are resolved."""
    if not src:
        return ""
    # Collapse <br> (with or without self-close) to \n first.
    with_breaks = re.sub(r"<br\s*/?>", "\n", src, flags=re.IGNORECASE)
    stripped = _TAG_RE.sub("", with_breaks)
    return (
        stripped.replace("&amp;", "&")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&nbsp;", " ")
    )


# ---------------------------------------------------------------------------
# Shared HTML helpers for tossup / bonus storage.
# ---------------------------------------------------------------------------

def _escape(text: str) -> str:
    return (
        text.replace("&", "&amp;")
        .replace("<", "&lt;")
        .replace(">", "&gt;")
    )


def words_to_html(words, breaks=None) -> str:
    """Render a list[Word]-style structure (list of list of dicts/Runs
    with t/b/i/u) back into the sanitized HTML string format used for
    `Prelude.html`, `Bonus.html`, `TossUp.html`.  Words are joined by a
    single space; indices in `breaks` get a `<br>` before them.
    Accepts both Pydantic Run objects and plain dicts."""
    if not words:
        return ""
    break_set = set(breaks or [])
    parts: list[str] = []
    for wi, word in enumerate(words):
        if wi > 0:
            parts.append("<br>" if wi in break_set else " ")
        for r in word:
            text = r.t if hasattr(r, "t") else r.get("t", "")
            if not text:
                continue
            is_b = bool(r.b if hasattr(r, "b") else r.get("b"))
            is_i = bool(r.i if hasattr(r, "i") else r.get("i"))
            is_u = bool(r.u if hasattr(r, "u") else r.get("u"))
            html = _escape(text)
            if is_u:
                html = f"<u>{html}</u>"
            if is_i:
                html = f"<i>{html}</i>"
            if is_b:
                html = f"<b>{html}</b>"
            parts.append(html)
    return sanitize_prelude_html("".join(parts))


_WORD_SPLIT = re.compile(r"\s+")


def html_to_word_count(html: str) -> int:
    """Count space-delimited words in the sanitized html string.  Used
    by tossup ops to shift preamble/mute/groups/splits when text is
    edited — the buzz-point annotations index into the tokenized word
    list, so inserting / deleting words changes their positions."""
    if not html:
        return 0
    text = prelude_html_to_text(html)
    toks = [t for t in _WORD_SPLIT.split(text.replace("\n", " ").strip()) if t]
    return len(toks)


def html_to_word_tokens(html: str) -> list[str]:
    """Flat list of word tokens (same tokenization as html_to_word_count).
    Useful for lint and for sanity-checking buzz-point indices."""
    if not html:
        return []
    text = prelude_html_to_text(html)
    return [t for t in _WORD_SPLIT.split(text.replace("\n", " ").strip()) if t]


class _RunExtractor(HTMLParser):
    """Walk a sanitized HTML string and emit flat `(text, b, i, u)`
    tuples honoring the current nesting of allowed tags.  <br> emits
    a run with text=" " so wordsize-tokenization + presence checks
    treat line breaks as word separators."""

    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.runs: list[tuple[str, bool, bool, bool]] = []
        self.b = 0
        self.i = 0
        self.u = 0

    def _emit(self, text: str) -> None:
        if not text:
            return
        self.runs.append((text, self.b > 0, self.i > 0, self.u > 0))

    def handle_starttag(self, tag, attrs):  # noqa: ANN001
        tag = tag.lower()
        if tag == "b":
            self.b += 1
        elif tag == "i":
            self.i += 1
        elif tag == "u":
            self.u += 1
        elif tag == "br":
            self._emit(" ")

    def handle_startendtag(self, tag, attrs):  # noqa: ANN001
        if tag.lower() == "br":
            self._emit(" ")

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag == "b" and self.b > 0:
            self.b -= 1
        elif tag == "i" and self.i > 0:
            self.i -= 1
        elif tag == "u" and self.u > 0:
            self.u -= 1

    def handle_data(self, data):
        self._emit(data)


def html_to_runs(html: str):
    """Return a flat `list[Run]`-shaped sequence of dicts suitable for
    building `models.Run` instances or feeding into lint helpers that
    walk runs linearly.  Imported where needed to avoid a cycle."""
    if not html:
        return []
    p = _RunExtractor()
    p.feed(html)
    p.close()
    from .models import Run
    return [Run(t=t, b=b, i=i, u=u) for (t, b, i, u) in p.runs]
