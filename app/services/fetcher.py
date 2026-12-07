from urllib.parse import urljoin

import httpx

from app.core.config import settings
from app.core.ssrf import UnsafeURLError, validate_url_async


class FetchError(Exception):
    pass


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
            headers={"User-Agent": settings.fetch_user_agent},
        )
    try:
        return await _fetch_with_redirects(client, url)
    finally:
        if own_client:
            await client.aclose()


async def _fetch_with_redirects(client: httpx.AsyncClient, url: str) -> FetchResult:
    current = url
    for _ in range(settings.fetch_max_redirects + 1):
        try:
            await validate_url_async(current)
        except UnsafeURLError as e:
            raise FetchError(f"Unsafe URL: {e}") from None

        try:
            async with client.stream("GET", current) as resp:
                if resp.is_redirect:
                    location = resp.headers.get("location")
                    if not location:
                        raise FetchError("Redirect without Location header")
                    current = urljoin(current, location)
                    continue

                if resp.status_code >= 400:
                    raise FetchError(f"HTTP {resp.status_code}")

                body = bytearray()
                async for chunk in resp.aiter_bytes():
                    body.extend(chunk)
                    if len(body) > settings.fetch_max_bytes:
                        raise FetchError("Response is too large")

                text = bytes(body).decode(resp.encoding or "utf-8", errors="replace")
                return FetchResult(text, resp.status_code, current)
        except httpx.HTTPError as e:
            raise FetchError(f"Network error: {type(e).__name__}") from None

    raise FetchError("Too many redirects")
