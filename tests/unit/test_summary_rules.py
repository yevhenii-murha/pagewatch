from app.core.i18n import MESSAGES
from app.services.diff_service import compute_diff
from app.services.summary.rules import RuleBasedSummaryProvider, parse_diff

provider = RuleBasedSummaryProvider()


async def test_price_increase_en():
    diff = compute_diff("Price: 1200", "Price: 1350")
    result = await provider.summarize(diff)
    assert "increased" in result.summary
    assert "12.5%" in result.summary
    assert result.importance == "low"


async def test_price_decrease_en():
    diff = compute_diff("Price 200", "Price 150")
    result = await provider.summarize(diff)
    assert "decreased" in result.summary
    assert "25.0%" in result.summary


async def test_price_increase_uk():
    diff = compute_diff("Ціна: 1200", "Ціна: 1350")
    result = await provider.summarize(diff, "uk")
    assert "зросло" in result.summary


async def test_unknown_language_falls_back_to_english():
    diff = compute_diff("Price 200", "Price 150")
    result = await provider.summarize(diff, "xx")
    assert "decreased" in result.summary


async def test_number_with_spaces():
    diff = compute_diff("1 200 UAH", "1 500 UAH")
    result = await provider.summarize(diff)
    assert "increased" in result.summary


async def test_text_line_changed():
    diff = compute_diff("Status: open", "Status: closed")
    result = await provider.summarize(diff)
    assert "→" in result.summary


async def test_added_lines():
    diff = compute_diff("a", "a\nb\nc\nd")
    result = await provider.summarize(diff)
    assert "Lines added: 3" in result.summary
    assert result.importance == "medium"


async def test_large_change_is_high_importance():
    old = "\n".join(f"old{i}" for i in range(6))
    new = "\n".join(f"new{i}" for i in range(6))
    result = await provider.summarize(compute_diff(old, new))
    assert result.importance == "high"


def test_parse_diff_skips_headers():
    removed, added = parse_diff("--- old\n+++ new\n@@ -1 +1 @@\n-a\n+b")
    assert removed == ["a"]
    assert added == ["b"]


def test_parse_diff_keeps_content_starting_with_dashes():
    removed, added = parse_diff("--- old\n+++ new\n@@ -1 +1 @@\n--- comment\n++ x")
    assert removed == ["-- comment"]
    assert added == ["+ x"]


def test_all_languages_have_same_keys():
    assert len({frozenset(table) for table in MESSAGES.values()}) == 1
