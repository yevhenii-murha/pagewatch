import httpx
import pytest

from app.core.config import settings
from app.services.check_errors import CheckErrorCode
from app.services.fetcher import FetchError, fetch


def make_client(handler):
    return httpx.AsyncClient(
        transport=httpx.MockTransport(handler), follow_redirects=False
    )


async def test_fetch_success():
    def handler(request):
        return httpx.Response(200, text="<html>hello</html>")

    async with make_client(handler) as client:
        result = await fetch("http://8.8.8.8/page", client)
    assert result.status_code == 200
    assert "hello" in result.text


async def test_fetch_http_error():
    def handler(request):
        return httpx.Response(404)

    async with make_client(handler) as client:
        with pytest.raises(FetchError, match="404"):
            await fetch("http://8.8.8.8/", client)


async def test_fetch_follows_safe_redirect():
    def handler(request):
        if request.url.path == "/start":
            return httpx.Response(302, headers={"location": "/final"})
        return httpx.Response(200, text="done")

    async with make_client(handler) as client:
        result = await fetch("http://8.8.8.8/start", client)
    assert result.text == "done"
    assert result.final_url == "http://8.8.8.8/final"


async def test_fetch_blocks_redirect_to_internal_address():
    def handler(request):
        return httpx.Response(302, headers={"location": "http://127.0.0.1/secret"})

    async with make_client(handler) as client:
        with pytest.raises(FetchError, match="Unsafe URL"):
            await fetch("http://8.8.8.8/", client)


async def test_fetch_rejects_unsafe_start_url():
    def handler(request):
        raise AssertionError("request must not be sent")

    async with make_client(handler) as client:
        with pytest.raises(FetchError, match="Unsafe URL"):
            await fetch("http://10.0.0.5/", client)


async def test_fetch_too_many_redirects():
    def handler(request):
        return httpx.Response(302, headers={"location": "/loop"})

    async with make_client(handler) as client:
        with pytest.raises(FetchError, match="Too many redirects"):
            await fetch("http://8.8.8.8/loop", client)


async def test_fetch_response_too_large(monkeypatch):
    monkeypatch.setattr("app.services.fetcher.settings.fetch_max_bytes", 100)

    def handler(request):
        return httpx.Response(200, content=b"x" * 1000)

    async with make_client(handler) as client:
        with pytest.raises(FetchError, match="too large"):
            await fetch("http://8.8.8.8/", client)


@pytest.mark.parametrize(
    ("status", "code"),
    [
        (401, CheckErrorCode.ACCESS_DENIED),
        (403, CheckErrorCode.ACCESS_DENIED),
        (400, CheckErrorCode.HTTP_ERROR),
        (404, CheckErrorCode.HTTP_ERROR),
        (407, CheckErrorCode.HTTP_ERROR),
        (429, CheckErrorCode.HTTP_ERROR),
        (500, CheckErrorCode.HTTP_ERROR),
        (503, CheckErrorCode.HTTP_ERROR),
    ],
)
async def test_error_code_by_status(status, code):
    async with make_client(lambda request: httpx.Response(status)) as client:
        with pytest.raises(FetchError) as caught:
            await fetch("http://8.8.8.8/", client)
    assert caught.value.code == code


async def test_user_agent_is_sent_on_every_hop(monkeypatch):
    monkeypatch.setattr(settings, "fetch_user_agent", "Pagewatch/test (+http://x)")
    seen = []

    def handler(request):
        seen.append((request.url.host, request.headers.get_list("user-agent")))
        if request.url.host == "8.8.8.8":
            return httpx.Response(302, headers={"location": "http://1.1.1.1/final"})
        return httpx.Response(200, text="done")

    async with make_client(handler) as client:
        await fetch("http://8.8.8.8/start", client)
    # Exactly one value: httpx's own default is replaced, not added to
    agent = ["Pagewatch/test (+http://x)"]
    assert seen == [("8.8.8.8", agent), ("1.1.1.1", agent)]


@pytest.mark.parametrize(
    ("location", "code"),
    [
        ("http://[broken/", CheckErrorCode.INVALID_REDIRECT),
        ("http://8.8.8.8:99999/", CheckErrorCode.BLOCKED_URL),
    ],
)
async def test_malformed_redirect_is_a_fetch_error(location, code):
    def handler(request):
        return httpx.Response(302, headers={"location": location})

    async with make_client(handler) as client:
        with pytest.raises(FetchError) as caught:
            await fetch("http://8.8.8.8/", client)
    assert caught.value.code == code


async def test_url_that_only_httpx_rejects_is_a_fetch_error():
    async with make_client(lambda request: httpx.Response(200)) as client:
        with pytest.raises(FetchError) as caught:
            await fetch("http://8.8.8.8/a\x01b", client)
    assert caught.value.code == CheckErrorCode.BLOCKED_URL
