"""Loading a page and extracting its text: the part that a scheduled check and the
"check selector" button share, so both always see the same page the same way."""

from dataclasses import dataclass

import httpx

from app.services.check_errors import CheckErrorCode
from app.services.extractor import (
    InvalidSelectorError,
    SelectorNotFoundError,
    TextTooLargeError,
    extract,
)
from app.services.fetcher import FetchError, fetch


class PageTextError(Exception):
    """Holds only a code: never a URL, a selector or another exception's text."""

    def __init__(self, code: CheckErrorCode):
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class PageText:
    text: str
    matches: int | None  # elements the selector found; None for the whole page
    status_code: int


async def load_page_text(
    url: str, css_selector: str | None, client: httpx.AsyncClient | None = None
) -> PageText:
    try:
        page = await fetch(url, client)
        extracted = extract(page.text, css_selector)
    except FetchError as e:
        raise PageTextError(e.code) from None
    except SelectorNotFoundError:
        raise PageTextError(CheckErrorCode.SELECTOR_NOT_FOUND) from None
    except InvalidSelectorError:
        raise PageTextError(CheckErrorCode.INVALID_SELECTOR) from None
    except TextTooLargeError:
        raise PageTextError(CheckErrorCode.TOO_LARGE) from None
    return PageText(extracted.text, extracted.matches, page.status_code)
