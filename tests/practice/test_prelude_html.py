"""Sanitizer regression tests — the whitelist lets exactly b/i/u/br
through, strips everything else, and translates block-level tags
(`<div>`, `<p>`, `<li>`) into `<br>` so newlines survive even when the
host presses Enter in a browser that inserts a `<div>` by default."""
from __future__ import annotations

import pytest

from practice.packet.prelude_html import prelude_html_to_text, sanitize_prelude_html


@pytest.mark.parametrize(
    "src,expected",
    [
        # Baseline: whitelisted tags pass through unchanged.
        ("<b>hello</b><br>world", "<b>hello</b><br>world"),
        ("plain", "plain"),
        ("", ""),
        # Chromium's default Enter produces nested <div>s; each one
        # must collapse to a <br> so newlines survive the round trip.
        ("<div>one</div><div>two</div>", "one<br>two"),
        ("<div>one</div><div>two</div><div>three</div>", "one<br>two<br>three"),
        ("a<div>b</div>", "a<br>b"),
        # Safari's Enter can produce <p> — same deal.
        ("<p>a</p><p><b>b</b></p>", "a<br><b>b</b>"),
        # Lone trailing <br> is trimmed so round-trips don't drift.
        ("<b>hello</b><br>", "<b>hello</b>"),
        # Everything else is stripped; content of script-ish tags is
        # dropped entirely so pasted XSS payloads can't survive.
        ("<script>alert(1)</script>safe", "safe"),
        ("<style>body{}</style>safe", "safe"),
        ("<iframe src='x'>bad</iframe>safe", "safe"),
        # Non-whitelist inline tags unwrap (text kept, tag dropped).
        ('<span style="color:red">x</span>', "x"),
        # Attributes on allowed tags are stripped.
        ('<b class="foo" onclick="hi">x</b>', "<b>x</b>"),
        # HTML entities decode on the way in, re-encode on the way out
        # (the parser enables convert_charrefs=True).
        ("5 &lt; 7", "5 &lt; 7"),
    ],
)
def test_sanitize(src: str, expected: str) -> None:
    assert sanitize_prelude_html(src) == expected


def test_idempotent() -> None:
    samples = [
        "<b>hello</b><br>world",
        "<div>a</div><p>b</p>",
        "<script>x</script><b>ok</b>",
        "plain line one<br>plain line two",
    ]
    for src in samples:
        once = sanitize_prelude_html(src)
        assert sanitize_prelude_html(once) == once, (
            f"non-idempotent for {src!r} -> {once!r}"
        )


@pytest.mark.parametrize(
    "src,expected",
    [
        ("<b>hello</b><br>world", "hello\nworld"),
        ("line 1<br>line 2<br>line 3", "line 1\nline 2\nline 3"),
        ("<br>starts blank", "\nstarts blank"),
        ("plain", "plain"),
        ("", ""),
        ("5 &lt; 7", "5 < 7"),
    ],
)
def test_html_to_text(src: str, expected: str) -> None:
    assert prelude_html_to_text(src) == expected
