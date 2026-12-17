import logging

from pydantic import ValidationError

from app.core.config import settings
from app.core.i18n import DEFAULT_LANGUAGE
from app.services.summary.base import Summary, SummaryError, SummaryProvider
from app.services.summary.rules import RuleBasedSummaryProvider

logger = logging.getLogger("pagewatch.summary")

TRUNCATION_MARK = "\n... [truncated]"


def truncate_diff(diff: str, limit: int) -> str:
    if len(diff) <= limit:
        return diff
    return diff[:limit] + TRUNCATION_MARK


def build_provider(name: str) -> SummaryProvider:
    if name == "rules":
        return RuleBasedSummaryProvider()
    raise SummaryError(f"Unknown summary provider: {name}")


class SummaryService:
    def __init__(
        self,
        provider: SummaryProvider | None = None,
        fallback: SummaryProvider | None = None,
    ):
        self.provider = provider or build_provider(settings.summary_provider)
        self.fallback = fallback or RuleBasedSummaryProvider()

    async def summarize(self, diff: str, language: str = DEFAULT_LANGUAGE) -> Summary:
        text = truncate_diff(diff, settings.summary_max_diff_chars)
        try:
            return await self.provider.summarize(text, language)
        except (SummaryError, ValidationError, TimeoutError):
            logger.warning("provider failed, using rule-based fallback", exc_info=True)
            return await self.fallback.summarize(text, language)
