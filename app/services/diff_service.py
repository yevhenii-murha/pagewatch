import difflib
import re

MAX_PATTERN_LENGTH = 200


class InvalidPatternError(Exception):
    pass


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
