"""What the change pages show: page numbers, times, links and diff lines."""

from urllib.parse import urlsplit

from app.services.diff_service import DiffLine, split_diff

# A longer diff is cut. The second limit is for pages with very long lines,
# where 500 lines could still be megabytes of text
MAX_DIFF_LINES = 500
MAX_DIFF_CHARS = 100_000


def page_number(raw: str) -> int:
    """The ?page= value; anything that is not a positive number is page 1."""
    try:
        return max(int(raw), 1)
    except ValueError:
        return 1


def safe_link(url: str) -> str | None:
    """The URL if it may become a link, or None for javascript: and the like.

    Escaping does not help here: a javascript: URL has nothing to escape.
    """
    try:
        parts = urlsplit(url)
    except ValueError:
        return None
    return url if parts.scheme in ("http", "https") and parts.netloc else None


def visible_diff(diff_text: str) -> tuple[list[DiffLine], bool]:
    """The lines to show, and whether the rest was cut off.

    Every returned line is visible on the page, so their number is the one to
    tell the user. The first hunk header is dropped before counting: the later
    ones mark skipped lines, but nothing is shown before the first.
    """
    lines = split_diff(diff_text[:MAX_DIFF_CHARS])
    if lines and lines[0].kind == "hunk":
        lines = lines[1:]
    truncated = len(diff_text) > MAX_DIFF_CHARS or len(lines) > MAX_DIFF_LINES
    return lines[:MAX_DIFF_LINES], truncated
