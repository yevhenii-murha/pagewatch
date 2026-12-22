import hashlib
import re
from typing import NamedTuple

from selectolax.lexbor import LexborHTMLParser

NOISE_TAGS = ["script", "style", "noscript", "template", "svg", "iframe"]

_SPACES = re.compile(r"[ \t\r\f\v\u00a0]+")
_BLANK_LINES = re.compile(r"\n{2,}")


class SelectorNotFoundError(Exception):
    pass


class InvalidSelectorError(Exception):
    pass


class Extraction(NamedTuple):
    text: str
    matches: int | None  # elements the selector found; None without a selector


def normalize_text(text: str) -> str:
    lines = (_SPACES.sub(" ", line).strip() for line in text.splitlines())
    return _BLANK_LINES.sub("\n", "\n".join(lines)).strip()


def extract(html: str, css_selector: str | None = None) -> Extraction:
    tree = LexborHTMLParser(html)
    tree.strip_tags(NOISE_TAGS)

    matches = None
    if css_selector:
        try:
            nodes = tree.css(css_selector)
        except Exception:
            raise InvalidSelectorError(css_selector) from None
        if not nodes:
            raise SelectorNotFoundError(css_selector)
        matches = len(nodes)
        text = "\n".join(node.text(separator="\n") for node in nodes)
    else:
        root = tree.body or tree.root
        text = root.text(separator="\n") if root else ""

    return Extraction(normalize_text(text), matches)


def extract_text(html: str, css_selector: str | None = None) -> str:
    return extract(html, css_selector).text


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
