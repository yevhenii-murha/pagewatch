import tracemalloc

import pytest
from selectolax.lexbor import LexborHTMLParser

from app.core.config import settings
from app.services.extractor import (
    NOISE_TAGS,
    InvalidSelectorError,
    SelectorNotFoundError,
    TextTooLargeError,
    content_hash,
    extract,
    extract_text,
    normalize_text,
)

HTML = """
<html>
  <head><title>T</title><style>.a { color: red }</style></head>
  <body>
    <script>var x = 1;</script>
    <div class="price">Price:   1200&nbsp;UAH</div>
    <div class="other">Banner</div>
    <noscript>Enable JS</noscript>
  </body>
</html>
"""


def test_extract_whole_page_removes_noise():
    text = extract_text(HTML)
    assert "Price: 1200 UAH" in text
    assert "Banner" in text
    assert "var x" not in text
    assert "color: red" not in text
    assert "Enable JS" not in text


def test_extract_by_selector():
    text = extract_text(HTML, ".price")
    assert text == "Price: 1200 UAH"


def test_selector_not_found():
    with pytest.raises(SelectorNotFoundError):
        extract_text(HTML, ".missing")


def test_invalid_selector():
    with pytest.raises(InvalidSelectorError):
        extract_text(HTML, "div[")


def test_whitespace_changes_do_not_change_hash():
    a = "<body><p>Hello   world</p>\n\n\n<p>Next</p></body>"
    b = "<body>\n<p>Hello world</p>\n<p>Next</p>\n</body>"
    assert content_hash(extract_text(a)) == content_hash(extract_text(b))


def test_real_text_change_changes_hash():
    a = "<body><div class='p'>1200</div></body>"
    b = "<body><div class='p'>1350</div></body>"
    assert content_hash(extract_text(a, ".p")) != content_hash(extract_text(b, ".p"))


def test_normalize_text():
    assert normalize_text("  a   b \n\n\n  c  ") == "a b\nc"


def test_hash_is_sha256_hex():
    h = content_hash("abc")
    assert len(h) == 64
    assert h == content_hash("abc")


# Text limit


@pytest.fixture
def max_chars(monkeypatch):
    def set_limit(value):
        monkeypatch.setattr(settings, "extract_max_chars", value)

    set_limit(500_000)  # Independent of the developer's .env
    return set_limit


def plain_extract(html, css_selector):
    """How the text was extracted before the limit existed."""
    tree = LexborHTMLParser(html)
    tree.strip_tags(NOISE_TAGS)
    nodes = tree.css(css_selector) if css_selector else [tree.body or tree.root]
    return normalize_text("\n".join(node.text(separator="\n") for node in nodes))


PAGES = [
    HTML,
    "",
    "just text",
    "<p>unclosed<p>next<div>a<b>b<i>c</b>d</i>e",
    "<div>a<div>b<p></p></div>c<div></div></div>tail<div> </div>",
    "<ul>\n <li>1</li>\n <li>2<ul><li>2.1</li></ul></li>\n</ul><!-- note -->end",
    "<table><tr><td>1</td>stray<td>2</td></tr></table><pre>a\n\n  b\tc</pre>",
    "<div>Ціна:&nbsp;1&#8239;200&thinsp;₴ &amp; 😀\u2028next\x0bline\x85end</div>",
    "<math><mi><![CDATA[x<y]]></mi></math><textarea><p>raw</p></textarea>",
    "<div>a<svg><text>gone</text></svg>b<template><p>gone</p></template>c</div>",
    "<frameset><frame></frameset>",
]
SELECTORS = [None, "*", "html", "head", "div", "p", "li", "div, p", "p, div", "*, div"]


@pytest.mark.parametrize("html", PAGES)
@pytest.mark.parametrize("selector", SELECTORS)
def test_text_within_limit_is_unchanged(max_chars, html, selector):
    try:
        text = extract_text(html, selector)
    except SelectorNotFoundError:
        assert not LexborHTMLParser(html).css(selector)
        return
    assert text == plain_extract(html, selector)


@pytest.mark.parametrize("selector", ["div", "*"])
def test_deep_nesting_is_stopped_early(max_chars, selector):
    # 44 KB of HTML that used to give 160 MB of text
    html = "<div>" * 4000 + "x" * 40_000
    assert extract(html).text == "x" * 40_000
    tracemalloc.start()
    try:
        with pytest.raises(TextTooLargeError):
            extract(html, selector)
        peak = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert peak < 10_000_000


@pytest.mark.parametrize(
    ("html", "selector", "size"),
    [
        ("x" * 50, None, 50),  # one text node
        ("<p>aaaa</p><p>bbbb</p>", None, 9),  # with the newline in between
        ("<p>aaaa</p><p>bbbb</p>", "p", 9),
        ("<div>aa<div>bb</div></div>", "div", 8),  # aa bb bb
        ("<p>aaaa</p>", "p, body p", 9),  # matched twice
        ("<p></p><p>a</p><p></p>", "p", 3),  # elements without text
        ("<p></p>" * 5, "p", 4),
        ("<p>a" + " " * 20 + "b</p>", "p", 22),  # blanks count
        ("<p>₴😀</p>", "p", 2),  # characters, not bytes
    ],
)
def test_limit_boundary(max_chars, html, selector, size):
    max_chars(size)
    assert extract_text(html, selector) == plain_extract(html, selector)
    max_chars(size - 1)
    with pytest.raises(TextTooLargeError):
        extract_text(html, selector)


def test_text_outside_the_match_does_not_count(max_chars):
    max_chars(5)
    assert extract_text("<p>" + "x" * 100 + "</p><b>price</b>", "b") == "price"
