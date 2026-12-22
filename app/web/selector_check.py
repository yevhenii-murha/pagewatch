"""The "check selector" button of the monitor form: what it runs and what it shows.

Nothing here touches the database: the values come from the form and the result
goes to the page.
"""

import asyncio
import logging
from dataclasses import dataclass, field

import httpx
from fastapi import status
from pydantic import ValidationError

from app.api.deps import check_limit, require_limit_settings
from app.core.errors import AppError
from app.models.user import User
from app.services.page_text import PageTextError, load_page_text
from app.web.monitor_forms import MonitorForm, field_errors

logger = logging.getLogger("pagewatch.selector_check")

EXCERPT_CHARS = 1000
# The fetcher's timeout is per network operation, so a site that sends a byte at
# a time could hold a page request open for hours. The worker can afford that.
TOTAL_TIMEOUT_SECONDS = 30

LIMIT = "selector_check"
require_limit_settings(LIMIT)


@dataclass
class SelectorCheck:
    """The outcome, with message keys rather than texts."""

    error_keys: list[str] = field(default_factory=list)
    matches: int | None = None
    excerpt: str = ""
    length: int = 0
    status_code: int = status.HTTP_200_OK
    headers: dict[str, str] = field(default_factory=dict)

    @property
    def truncated(self) -> bool:
        return self.length > len(self.excerpt)


async def http_client() -> httpx.AsyncClient | None:
    """None makes the fetcher open its own client; tests override this."""
    return None


async def check_selector(
    form: MonitorForm, user: User, client: httpx.AsyncClient | None
) -> SelectorCheck:
    try:
        target = form.to_check_target()
    except ValidationError as e:
        # Before the limit: nothing is fetched for an empty URL
        return SelectorCheck(
            error_keys=list(field_errors(e).values()),
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
        )
    try:
        check_limit(LIMIT, str(user.id))
    except AppError as e:
        # Shown beside the button, not as an error page: the form stays filled in
        return SelectorCheck(
            error_keys=[f"error_{e.code}"],
            status_code=e.status_code,
            headers=dict(e.headers or {}),
        )
    try:
        async with asyncio.timeout(TOTAL_TIMEOUT_SECONDS):
            page = await load_page_text(target.url, target.css_selector, client)
    except PageTextError as e:
        # The check itself worked, and this is its answer: hence a 200
        return SelectorCheck(error_keys=[f"check_error_{e.code}"])
    except TimeoutError:
        return SelectorCheck(error_keys=["check_error_fetch_failed"])
    except Exception as e:
        # A stranger's page can break a parser in unforeseen ways. The traceback
        # could hold the URL or the text, so only the type is logged.
        logger.error("selector check failed: %s", type(e).__name__)
        return SelectorCheck(error_keys=["error_http_error"])
    return SelectorCheck(
        matches=page.matches,
        excerpt=page.text[:EXCERPT_CHARS],
        length=len(page.text),
    )
