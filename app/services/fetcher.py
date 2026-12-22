from urllib.parse import urljoin

import httpx

from app.core.config import settings
from app.core.ssrf import HostResolutionError, UnsafeURLError, validate_url_async
from app.services.check_errors import CheckErrorCode

# Only these carry a Location to follow; 300 and 304 do not, though httpx counts
# them in is_redirect
REDIRECT_STATUSES = frozenset({301, 302, 303, 307, 308})
ACCESS_DENIED_STATUSES = frozenset({401, 403})


class FetchError(Exception):
    def __init__(self, message: str, code: CheckErrorCode):
        super().__init__(message)
        self.code = code


class FetchResult:
    def __init__(self, text: str, status_code: int, final_url: str):
        self.text = text
        self.status_code = status_code
        self.final_url = final_url


async def fetch(url: str, client: httpx.AsyncClient | None = None) -> FetchResult:
    own_client = client is None
    if client is None:
        client = httpx.AsyncClient(
            timeout=settings.fetch_timeout_seconds,
            follow_redirects=False,
        )
    try:
        return await _fetch_with_redirects(client, url)
    finally:
        if own_client:
            await client.aclose()


async def _fetch_with_redirects(client: httpx.AsyncClient, url: str) -> FetchResult:
    # Set on each request, not on the client, so every hop carries it whichever
    # client is used
    headers = {"User-Agent": settings.fetch_user_agent}
    current = url
    for _ in range(settings.fetch_max_redirects + 1):
        try:
            await validate_url_async(current)
        except HostResolutionError as e:
            raise FetchError(f"Unsafe URL: {e}", CheckErrorCode.DNS_FAILED) from None
        except UnsafeURLError as e:
            raise FetchError(f"Unsafe URL: {e}", CheckErrorCode.BLOCKED_URL) from None

        try:
            async with client.stream("GET", current, headers=headers) as resp:
                if resp.status_code in REDIRECT_STATUSES:
                    location = resp.headers.get("location")
                    if not location:
                        raise FetchError(
                            "Redirect without Location header",
                            CheckErrorCode.INVALID_REDIRECT,
                        )
                    try:
                        current = urljoin(current, location)
                    except ValueError:
                        raise FetchError(
                            "Malformed Location header",
                            CheckErrorCode.INVALID_REDIRECT,
                        ) from None
                    continue

                if resp.status_code in ACCESS_DENIED_STATUSES:
                    raise FetchError(
                        f"HTTP {resp.status_code}", CheckErrorCode.ACCESS_DENIED
                    )

                # Not only 4xx/5xx: a 304 or 300 carries no page to compare either
                if not resp.is_success:
                    raise FetchError(
                        f"HTTP {resp.status_code}", CheckErrorCode.HTTP_ERROR
                    )

                body = bytearray()
                async for chunk in resp.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > settings.fetch_max_bytes:
                        raise FetchError(
                            "Response is too large", CheckErrorCode.TOO_LARGE
                        )

                text = bytes(body).decode(resp.encoding or "utf-8", errors="replace")
                return FetchResult(text, resp.status_code, current)
        except httpx.InvalidURL:
            # Not an HTTPError: httpx is stricter about URLs than urlparse
            raise FetchError("Malformed URL", CheckErrorCode.BLOCKED_URL) from None
        except httpx.HTTPError as e:
            raise FetchError(
                f"Network error: {type(e).__name__}", CheckErrorCode.FETCH_FAILED
            ) from None

    raise FetchError("Too many redirects", CheckErrorCode.TOO_MANY_REDIRECTS)
