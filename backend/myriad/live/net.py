"""The only way out to the internet for live data.

The address that a name leads to is checked, and the connection goes to exactly that address. A
website can therefore not point Myriad at this computer, the home network or a cloud's metadata
service, neither directly, through a redirect, nor by changing its DNS answer after the check.
"""

import ipaddress
import re
import socket
import time
from collections.abc import Callable
from dataclasses import dataclass
from urllib.parse import urljoin

import httpcore
import httpx

from ..config.live import (
    CONNECT_SECONDS,
    READ_SECONDS,
    REDIRECTS_MAX,
    RESPONSE_MAX,
    TOTAL_SECONDS,
)
from ..models import ModelError

# The same for everyone. It says nothing about the user or the computer.
HEADERS = {
    "User-Agent": "Mozilla/5.0 (compatible; Myriad)",
    "Accept-Language": "*",
}
_NAT64 = ipaddress.ip_network("64:ff9b::/96")

Origin = tuple[str, str, int]


@dataclass(frozen=True)
class Response:
    url: str  # after redirects
    status: int
    kind: str  # the content type without its parameters
    body: bytes


def is_public(address: str) -> bool:
    ip = ipaddress.ip_address(address.partition("%")[0])
    if isinstance(ip, ipaddress.IPv6Address):
        # An IPv4 address can be written inside an IPv6 one.
        inside = ip.ipv4_mapped or ip.sixtofour or (ip.teredo and ip.teredo[1])
        if ip in _NAT64:
            inside = ipaddress.IPv4Address(int(ip) & 0xFFFFFFFF)
        if inside:
            return is_public(str(inside))
    return ip.is_global and not ip.is_multicast


def origin(url: str) -> Origin:
    """Scheme, host and port, or an error if it is no address of a website."""
    try:
        parts = httpx.URL(url)
        port = parts.port or {"http": 80, "https": 443}[parts.scheme]
    except (httpx.InvalidURL, KeyError, ValueError, TypeError) as error:
        raise ModelError("bad_address") from error
    if not parts.host or parts.userinfo:
        raise ModelError("bad_address")
    return parts.scheme, parts.raw_host.decode("ascii").lower(), port


def _resolve(host: str, port: int) -> list[str]:
    found = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(str(entry[4][0]) for entry in found))


class _Tidy(httpcore.NetworkStream):
    """Some websites say twice that the answer comes in chunks. Browsers accept that but h11 does not,
    so the repeated line is left out. Anything else is passed on as it is. Each connection is only
    used for one request, so only the start of what it answers has to be looked at."""

    _LIMIT = 100_000  # as much as h11 accepts
    _CHUNKED = re.compile(rb"\r\ntransfer-encoding:[ \t]*chunked[ \t]*(?=\r\n)", re.IGNORECASE)

    def __init__(self, stream: httpcore.NetworkStream):
        self._stream, self._ready, self._started = stream, b"", False

    def read(self, max_bytes, timeout=None):
        if not self._started:
            self._ready, self._started = self._start(max_bytes, timeout), True
        if self._ready:
            part, self._ready = self._ready[:max_bytes], self._ready[max_bytes:]
            return part
        return self._stream.read(max_bytes, timeout)

    def _start(self, max_bytes, timeout) -> bytes:
        until, got, before = time.monotonic() + TOTAL_SECONDS, b"", b""
        while len(got) < self._LIMIT:
            head, end, body = got.partition(b"\r\n\r\n")
            if end and re.match(rb"HTTP/1\.1 1\d\d", head):
                before, got = before + head + end, body  # an early message, the answer comes after
                continue
            if end:
                first = self._CHUNKED.search(head + b"\r\n")
                if first:
                    rest = self._CHUNKED.sub(b"", head[first.end() :] + b"\r\n")
                    head = head[: first.end()] + rest.removesuffix(b"\r\n")
                return before + head + end + body
            if time.monotonic() > until:
                raise httpcore.ReadTimeout("The headers took too long")
            part = self._stream.read(max_bytes, timeout)
            if not part:
                break
            got += part
        return before + got

    def write(self, buffer, timeout=None):
        self._stream.write(buffer, timeout)

    def close(self):
        self._stream.close()

    def start_tls(self, ssl_context, server_hostname=None, timeout=None):
        return _Tidy(self._stream.start_tls(ssl_context, server_hostname, timeout))

    def get_extra_info(self, info):
        return self._stream.get_extra_info(info)


class _Guard(httpcore.NetworkBackend):
    """Opens connections, but only to public addresses and the one place the user has allowed."""

    def __init__(self, net: "Net", allowed: Origin | None):
        self._net, self._allowed = net, allowed

    def connect_tcp(self, host, port, timeout=None, local_address=None, socket_options=None):
        try:
            addresses = self._net.resolve(host.strip("[]"), port)
        except OSError as error:
            raise httpcore.ConnectError(str(error)) from error
        if self._allowed and (host.strip("[]"), port) == (self._allowed[1].strip("[]"), port):
            # Allowed by the user, but nobody has a search service at a link-local address.
            fine = port == self._allowed[2] and not any(
                ipaddress.ip_address(a.partition("%")[0]).is_link_local for a in addresses
            )
        else:
            fine = all(is_public(a) for a in addresses)
        if not addresses or not fine:
            raise ModelError("address_blocked", host)
        for n, address in enumerate(addresses):
            try:
                return _Tidy(self._net.connect(address, port, timeout, socket_options))
            except (httpcore.ConnectError, httpcore.ConnectTimeout):
                if n == len(addresses) - 1:
                    raise
        raise AssertionError("unreachable")

    def sleep(self, seconds):
        time.sleep(seconds)


def _connect(address, port, timeout, socket_options):
    return httpcore.SyncBackend().connect_tcp(
        address, port, timeout=timeout, socket_options=socket_options
    )


class Net:
    def __init__(
        self,
        resolve: Callable[[str, int], list[str]] = _resolve,
        connect: Callable = _connect,
    ):
        self.resolve, self.connect = resolve, connect

    def _transport(self, allowed: Origin | None) -> httpx.HTTPTransport:
        # Proxy settings are ignored, because a proxy would look up the address on its own.
        transport = httpx.HTTPTransport(
            trust_env=False, limits=httpx.Limits(max_keepalive_connections=0)
        )
        # httpx has no public way to choose how connections are opened. A test fails if this stops
        # working, and httpx is pinned.
        transport._pool._network_backend = _Guard(self, allowed)
        return transport

    def get(
        self, url: str, headers: dict[str, str] | None = None, *, allowed: Origin | None = None
    ) -> Response:
        """Follows redirects itself, so that a key never goes to another website. `allowed` is a
        local address that the user has explicitly allowed."""
        start, secret = origin(url), headers or {}
        until = time.monotonic() + TOTAL_SECONDS
        timeout = httpx.Timeout(READ_SECONDS, connect=CONNECT_SECONDS)
        try:
            with httpx.Client(
                transport=self._transport(allowed), timeout=timeout, trust_env=False
            ) as client:
                for _ in range(REDIRECTS_MAX + 1):
                    here = origin(url)
                    if start[0] == "https" and here[0] != "https":
                        raise ModelError("address_blocked", here[1])
                    client.cookies.clear()
                    sent = HEADERS | (secret if here == start else {})
                    with client.stream("GET", url, headers=sent) as reply:
                        if reply.is_redirect:
                            url = urljoin(url, reply.headers["location"])
                            continue
                        return Response(
                            url=str(reply.url),
                            status=reply.status_code,
                            kind=reply.headers.get("content-type", "").partition(";")[0].lower(),
                            body=self._body(reply, until),
                        )
        except httpx.TimeoutException as error:
            raise ModelError("site_slow", start[1]) from error
        except (httpx.HTTPError, httpx.InvalidURL) as error:
            raise ModelError("site_unreachable", start[1]) from error
        raise ModelError("site_refused", start[1])

    @staticmethod
    def _body(reply: httpx.Response, until: float) -> bytes:
        parts, size = [], 0
        for part in reply.iter_bytes():
            size += len(part)
            if size > RESPONSE_MAX:
                raise ModelError("page_too_large", reply.url.host)
            if time.monotonic() > until:
                raise ModelError("site_slow", reply.url.host)
            parts.append(part)
        return b"".join(parts)
