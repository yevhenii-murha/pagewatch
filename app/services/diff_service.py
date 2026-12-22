import difflib
import re
from typing import Literal, NamedTuple

MAX_PATTERN_LENGTH = 200


class InvalidPatternError(Exception):
    pass


class DiffLine(NamedTuple):
    kind: Literal["added", "removed", "context", "hunk"]
    text: str  # without the "+", "-" or " " marker


def compile_patterns(patterns: list[str]) -> list[re.Pattern[str]]:
    compiled = []
    for p in patterns:
        if len(p) > MAX_PATTERN_LENGTH:
            raise InvalidPatternError(p[:30])
        try:
            compiled.append(re.compile(p))
        except re.error:
            raise InvalidPatternError(p) from None
    return compiled


def filter_lines(text: str, patterns: list[re.Pattern[str]]) -> list[str]:
    return [
        line for line in text.splitlines() if not any(p.search(line) for p in patterns)
    ]


def compute_diff(old: str, new: str, patterns: list[str] | None = None) -> str:
    compiled = compile_patterns(patterns or [])
    old_lines = filter_lines(old, compiled)
    new_lines = filter_lines(new, compiled)
    if old_lines == new_lines:
        return ""
    return "\n".join(
        difflib.unified_diff(
            old_lines, new_lines, fromfile="old", tofile="new", lineterm="", n=1
        )
    )


def split_diff(diff: str) -> list[DiffLine]:
    """The lines of a compute_diff result in order, without the file header."""
    lines = diff.splitlines()
    # Only at the very top: further down, "--- x" is a removed line "-- x"
    if len(lines) >= 2 and lines[0].startswith("--- ") and lines[1].startswith("+++ "):
        lines = lines[2:]
    result = []
    for line in lines:
        if line.startswith("@@"):
            result.append(DiffLine("hunk", line))
        elif line.startswith("-"):
            result.append(DiffLine("removed", line[1:]))
        elif line.startswith("+"):
            result.append(DiffLine("added", line[1:]))
        else:
            result.append(DiffLine("context", line.removeprefix(" ")))
    return result
