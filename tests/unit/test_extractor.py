import pytest

from app.services.extractor import (
    InvalidSelectorError,
    SelectorNotFoundError,
    content_hash,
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
