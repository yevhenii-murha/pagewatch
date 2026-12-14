import re

from app.core.i18n import DEFAULT_LANGUAGE, translate
from app.services.summary.base import Importance, Summary

_NUMBER = re.compile(r"\d[\d\s.,]*\d|\d")


def parse_diff(diff: str) -> tuple[list[str], list[str]]:
    removed: list[str] = []
    added: list[str] = []
    lines = diff.splitlines()
    if len(lines) >= 2 and lines[0].startswith("--- ") and lines[1].startswith("+++ "):
        lines = lines[2:]
    for line in lines:
        if line.startswith("@@"):
            continue
        if line.startswith("-"):
            removed.append(line[1:].strip())
        elif line.startswith("+"):
            added.append(line[1:].strip())
    return removed, added


def _to_float(raw: str) -> float | None:
    cleaned = raw.replace(" ", "").replace("\u00a0", "").replace(",", ".")
    try:
        return float(cleaned)
    except ValueError:
        return None


def _numeric_change(old: str, new: str, language: str) -> str | None:
    old_nums, new_nums = _NUMBER.findall(old), _NUMBER.findall(new)
    if len(old_nums) != 1 or len(new_nums) != 1:
        return None
    a, b = _to_float(old_nums[0]), _to_float(new_nums[0])
    if a is None or b is None or a == b or a == 0:
        return None
    return translate(
        "numeric_up" if b > a else "numeric_down",
        language,
        old=old_nums[0].strip(),
        new=new_nums[0].strip(),
        percent=f"{abs(b - a) / abs(a) * 100:.1f}",
    )


def _importance(removed: int, added: int) -> Importance:
    total = removed + added
    if total >= 10:
        return "high"
    if total >= 3:
        return "medium"
    return "low"


class RuleBasedSummaryProvider:
    async def summarize(self, diff: str, language: str = DEFAULT_LANGUAGE) -> Summary:
        removed, added = parse_diff(diff)
        importance = _importance(len(removed), len(added))

        if len(removed) == 1 and len(added) == 1:
            text = _numeric_change(removed[0], added[0], language) or translate(
                "line_changed", language, old=removed[0], new=added[0]
            )
        elif removed or added:
            text = translate(
                "lines_changed", language, added=len(added), removed=len(removed)
            )
            if added:
                text += translate("example_new", language, example=added[0])
        else:
            text = translate("no_visible_text", language)

        return Summary(summary=text[:1000], importance=importance)
