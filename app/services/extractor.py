import hashlib
import re
from collections import Counter
from typing import NamedTuple

from selectolax.lexbor import LexborHTMLParser, LexborNode

from app.core.config import settings

NOISE_TAGS = ["script", "style", "noscript", "template", "svg", "iframe"]

_SPACES = re.compile(r"[ \t\r\f\v\u00a0]+")
_BLANK_LINES = re.compile(r"\n{2,}")


class SelectorNotFoundError(Exception):
    pass


class InvalidSelectorError(Exception):
    pass


class TextTooLargeError(Exception):
    pass


class Extraction(NamedTuple):
    text: str
    matches: int | None  # elements the selector found; None without a selector


def normalize_text(text: str) -> str:
    lines = (_SPACES.sub(" ", line).strip() for line in text.splitlines())
    return _BLANK_LINES.sub("\n", "\n".join(lines)).strip()


def _collect_text(root: LexborNode, nodes: list[LexborNode], max_chars: int) -> str:
    """The same as "\\n".join(node.text(separator="\\n") for node in nodes), but it
    raises TextTooLargeError before a text longer than max_chars is built.

    Nested matches repeat the same text once per level, so asking each node for its
    text is quadratic. Here root is walked once: the text of an element is a run of
    consecutive fragments, and a fragment counts once per match it is inside.
    """
    # "div, .price" returns an element twice when both parts match it
    repeats = Counter(node.mem_id for node in nodes)
    fragments: list[str] = []
    runs: dict[int, tuple[int, int]] = {}  # match -> its fragments[start:end]
    open_elements: list[tuple[int, int]] = []  # (element, index of first fragment)
    open_matches = 0
    # Every fragment ends with a newline and so does a match without any text;
    # the very last newline is not part of the result
    size = -1

    def close_last() -> None:
        nonlocal open_matches, size
        element, start = open_elements.pop()
        if count := repeats.get(element, 0):
            runs[element] = (start, len(fragments))
            open_matches -= count
            if start == len(fragments):
                size += count

    for node in root.traverse(include_text=True):
        if open_elements:
            parent = node.parent.mem_id
            while open_elements[-1][0] != parent:
                close_last()
        if not node.is_text_node:
            open_elements.append((node.mem_id, len(fragments)))
            open_matches += repeats.get(node.mem_id, 0)
        elif open_matches and (fragment := node.text_content) is not None:
            fragments.append(fragment)
            size += open_matches * (len(fragment) + 1)
        if size > max_chars:
            raise TextTooLargeError
    while open_elements:
        close_last()
    if size > max_chars:
        raise TextTooLargeError

    return "\n".join("\n".join(fragments[slice(*runs[node.mem_id])]) for node in nodes)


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
        text = _collect_text(tree.root, nodes, settings.extract_max_chars)
    else:
        root = tree.body or tree.root
        text = _collect_text(root, [root], settings.extract_max_chars) if root else ""

    return Extraction(normalize_text(text), matches)


def extract_text(html: str, css_selector: str | None = None) -> str:
    return extract(html, css_selector).text


def content_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()
