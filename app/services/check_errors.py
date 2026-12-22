from enum import StrEnum


class CheckErrorCode(StrEnum):
    """Why a check failed. Stored in Monitor.last_error, so only these values:
    never exception text, URLs or selectors."""

    FETCH_FAILED = "fetch_failed"  # network error or timeout
    DNS_FAILED = "dns_failed"  # the host name does not resolve
    ACCESS_DENIED = "access_denied"  # 401 or 403: the site refuses the check
    HTTP_ERROR = "http_error"  # any other response that is not 2xx
    INVALID_REDIRECT = "invalid_redirect"  # no usable Location header
    BLOCKED_URL = "blocked_url"  # rejected by the SSRF check
    TOO_LARGE = "too_large"  # the response, or the text extracted from it
    TOO_MANY_REDIRECTS = "too_many_redirects"
    SELECTOR_NOT_FOUND = "selector_not_found"
    INVALID_SELECTOR = "invalid_selector"
    INVALID_PATTERN = "invalid_pattern"
