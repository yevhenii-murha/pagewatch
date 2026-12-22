import asyncio
import ipaddress
import socket
from urllib.parse import urlparse


class UnsafeURLError(ValueError):
    pass


class HostResolutionError(UnsafeURLError):
    """The host does not resolve: more likely a typo or an outage than an attack."""


ALLOWED_SCHEMES = {"http", "https"}


def _is_public_ip(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return ip.is_global and not ip.is_multicast


def validate_url(url: str) -> None:
    try:
        _validate_url(url)
    except UnsafeURLError:
        raise
    except ValueError:
        # urlparse, .port and the IDNA codec reject malformed URLs with plain
        # ValueErrors, whose text can quote the URL
        raise UnsafeURLError("URL is malformed") from None


def _validate_url(url: str) -> None:
    parsed = urlparse(url)

    if parsed.scheme not in ALLOWED_SCHEMES:
        raise UnsafeURLError("Only http and https URLs are allowed")

    host = parsed.hostname
    if not host:
        raise UnsafeURLError("URL has no host")

    if parsed.username or parsed.password:
        raise UnsafeURLError("URLs with credentials are not allowed")

    try:
        infos = socket.getaddrinfo(host, parsed.port or 80, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        raise HostResolutionError("Host cannot be resolved") from None

    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not _is_public_ip(ip):
            raise UnsafeURLError("URL points to a non-public address")


async def validate_url_async(url: str) -> None:
    await asyncio.to_thread(validate_url, url)
