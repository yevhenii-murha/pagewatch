import pytest

from app.services.diff_service import InvalidPatternError, compute_diff


def test_identical_texts_have_no_diff():
    assert compute_diff("a\nb", "a\nb") == ""


def test_real_change_produces_diff():
    diff = compute_diff("price: 1200", "price: 1350")
    assert "-price: 1200" in diff
    assert "+price: 1350" in diff


def test_ignored_lines_do_not_count_as_change():
    old = "price: 1200\nupdated: 2026-01-01"
    new = "price: 1200\nupdated: 2026-01-02"
    assert compute_diff(old, new, [r"^updated:"]) == ""


def test_change_outside_ignored_lines_is_detected():
    old = "price: 1200\nupdated: 2026-01-01"
    new = "price: 1350\nupdated: 2026-01-02"
    diff = compute_diff(old, new, [r"^updated:"])
    assert "+price: 1350" in diff
    assert "updated" not in diff


def test_invalid_pattern_raises():
    with pytest.raises(InvalidPatternError):
        compute_diff("a", "b", ["("])


def test_too_long_pattern_raises():
    with pytest.raises(InvalidPatternError):
        compute_diff("a", "b", ["a" * 500])
