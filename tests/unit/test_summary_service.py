import pytest

from app.services.summary.base import Summary, SummaryError
from app.services.summary.service import SummaryService, truncate_diff


class BrokenProvider:
    async def summarize(self, diff, language="en"):
        raise SummaryError("boom")


class RecordingProvider:
    def __init__(self):
        self.received = None

    async def summarize(self, diff, language="en"):
        self.received = (diff, language)
        return Summary(summary="ok", importance="low")


async def test_fallback_on_provider_error():
    service = SummaryService(provider=BrokenProvider())
    result = await service.summarize("-a\n+b", "en")
    assert result.summary


async def test_language_is_passed_to_provider():
    provider = RecordingProvider()
    await SummaryService(provider=provider).summarize("-a\n+b", "uk")
    assert provider.received[1] == "uk"


async def test_large_diff_is_truncated(monkeypatch):
    monkeypatch.setattr(
        "app.services.summary.service.settings.summary_max_diff_chars", 10
    )
    provider = RecordingProvider()
    await SummaryService(provider=provider).summarize("x" * 100, "en")
    assert provider.received[0].endswith("[truncated]")
    assert len(provider.received[0]) < 100


def test_truncate_short_diff_unchanged():
    assert truncate_diff("abc", 10) == "abc"


def test_unknown_provider_name_raises():
    from app.services.summary.service import build_provider

    with pytest.raises(SummaryError):
        build_provider("nope")
