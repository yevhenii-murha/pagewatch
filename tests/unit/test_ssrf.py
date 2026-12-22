import pytest

from app.core.ssrf import UnsafeURLError, validate_url


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1",
        "http://127.0.0.1:8000/health",
        "http://localhost",
        "http://localhost:5432",
        "http://10.0.0.5",
        "http://192.168.1.1",
        "http://172.16.0.1",
        "http://169.254.169.254/latest/meta-data/",
        "http://0.0.0.0",
        "http://[::1]/",
        "ftp://example.com/file",
        "file:///etc/passwd",
        "javascript:alert(1)",
        "http://user:pass@example.com",
        "not a url",
        "http://8.8.8.8:99999/",
        "http://8.8.8.8:port/",
        "http://[broken/",
        "http://" + "a" * 70 + ".example/",
        "",
    ],
)
def test_unsafe_urls_are_rejected(url):
    with pytest.raises(UnsafeURLError):
        validate_url(url)


def test_public_ip_is_allowed():
    validate_url("http://8.8.8.8")


def test_public_ip_https_is_allowed():
    validate_url("https://1.1.1.1/path?q=1")
