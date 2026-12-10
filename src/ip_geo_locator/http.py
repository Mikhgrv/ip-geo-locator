"""Small HTTP client on top of :mod:`urllib` with a timeout and clear error kinds."""

from __future__ import annotations

import base64
import functools
import http.client
import re
import json
import logging
import socket
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from typing import Any, Dict, Optional

from ip_geo_locator import __version__

LOG = logging.getLogger(__name__)

USER_AGENT = f"ip-geo-locator/{__version__} (Python urllib)"

# Error kinds
TIMEOUT = "timeout"
RATE_LIMIT = "rate_limit"
AUTH = "auth"
NOT_FOUND = "not_found"
HTTP = "http"
NETWORK = "network"
BAD_DATA = "bad_data"
TOO_LARGE = "too_large"

KIND_TEXT = {
    TIMEOUT: "таймаут",
    RATE_LIMIT: "забагато запитів (HTTP 429)",
    AUTH: "неправильний ключ або немає доступу",
    NOT_FOUND: "немає даних",
    HTTP: "помилка сервера",
    NETWORK: "немає з'єднання",
    BAD_DATA: "незрозуміла відповідь",
    TOO_LARGE: "файл завеликий",
}


class HttpError(Exception):
    """A failed request. ``kind`` is one of the module constants."""

    def __init__(self, kind: str, message: str = "", status: Optional[int] = None,
                 body: bytes = b"") -> None:
        super().__init__(message or kind)
        self.kind = kind
        self.status = status
        self.body = body

    @property
    def user_text(self) -> str:
        """Short Ukrainian description for the "Notes" column."""
        text = KIND_TEXT.get(self.kind, self.kind)
        if self.kind == HTTP and self.status:
            text = f"{text} (HTTP {self.status})"
        return text

    def json_body(self) -> Optional[Dict[str, Any]]:
        """Decode the error body as JSON when possible."""
        try:
            value = json.loads(self.body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError):
            return None
        return value if isinstance(value, dict) else None


@dataclass
class HttpResponse:
    """A successful response."""

    status: int
    body: bytes
    headers: Dict[str, str] = field(default_factory=dict)

    def json(self) -> Any:
        """Decode the body as UTF-8 JSON."""
        try:
            return json.loads(self.body.decode("utf-8"))
        except (ValueError, UnicodeDecodeError) as exc:
            raise HttpError(BAD_DATA, f"invalid JSON: {exc}") from None


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    """HTTPS to a host whose address we already know (from DNS-over-HTTPS).

    TLS still uses the host name for SNI and certificate checks; only the address
    lookup is skipped. Hosts missing from ``pinned`` (redirects, proxies) resolve
    as usual.
    """

    def __init__(self, host: str, *args: Any, pinned: Optional[Dict[str, str]] = None,
                 **kwargs: Any) -> None:
        super().__init__(host, *args, **kwargs)
        self._pinned = pinned or {}

    def connect(self) -> None:
        address = self._pinned.get(self.host)
        if address is None or self._tunnel_host:
            super().connect()
            return
        sock = socket.create_connection((address, self.port), self.timeout,
                                        self.source_address)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


class _PinnedHTTPSHandler(urllib.request.HTTPSHandler):
    def __init__(self, pinned: Dict[str, str]) -> None:
        super().__init__()
        self._pinned = pinned

    def https_open(self, req: urllib.request.Request) -> Any:
        return self.do_open(functools.partial(_PinnedHTTPSConnection, pinned=self._pinned),
                            req, context=self._context)


class HttpClient:
    """Performs GET requests. Replace it with a fake object in tests."""

    def __init__(self, timeout: float = 10.0, user_agent: str = USER_AGENT) -> None:
        self.timeout = timeout
        self.user_agent = user_agent

    def get(self, url: str, auth: Optional[tuple] = None,
            max_bytes: Optional[int] = None,
            pinned: Optional[Dict[str, str]] = None,
            timeout: Optional[float] = None,
            headers: Optional[Dict[str, str]] = None,
            data: Optional[bytes] = None) -> HttpResponse:
        """GET ``url`` (POST when ``data`` is given); raise :class:`HttpError` on any problem.

        ``pinned`` maps host names to IP addresses to connect to without asking DNS.
        ``headers`` are added to the request (e.g. an API key header).
        """
        all_headers = {"User-Agent": self.user_agent, "Accept": "application/json, */*"}
        if auth:
            token = base64.b64encode(f"{auth[0]}:{auth[1]}".encode("utf-8")).decode("ascii")
            all_headers["Authorization"] = "Basic " + token
        if data is not None:
            all_headers["Content-Type"] = "application/json"
        all_headers.update(headers or {})
        method = "POST" if data is not None else "GET"
        request = urllib.request.Request(url, data=data, headers=all_headers, method=method)
        LOG.debug("%s %s", method, re.sub(r"([?&]key=)[^&]+", r"\1***", url))
        try:
            opener = (urllib.request.build_opener(_PinnedHTTPSHandler(pinned)) if pinned
                      else urllib.request.build_opener())
            with opener.open(request, timeout=timeout or self.timeout) as resp:
                limit = max_bytes + 1 if max_bytes else -1
                body = resp.read(limit)
                if max_bytes and len(body) > max_bytes:
                    raise HttpError(TOO_LARGE, f"more than {max_bytes} bytes")
                return HttpResponse(resp.status, body, dict(resp.headers.items()))
        except urllib.error.HTTPError as exc:
            body = b""
            try:
                body = exc.read() or b""
            except Exception:  # noqa: BLE001 - body is optional
                body = b""
            raise _classify_status(exc.code, body) from None
        except urllib.error.URLError as exc:
            if isinstance(exc.reason, socket.timeout) or "timed out" in str(exc.reason):
                raise HttpError(TIMEOUT, str(exc.reason)) from None
            raise HttpError(NETWORK, str(exc.reason)) from None
        except (socket.timeout, TimeoutError) as exc:
            raise HttpError(TIMEOUT, str(exc)) from None
        except (ConnectionError, OSError) as exc:
            raise HttpError(NETWORK, str(exc)) from None

    def get_json(self, url: str, auth: Optional[tuple] = None) -> Any:
        """GET ``url`` and decode JSON."""
        return self.get(url, auth=auth).json()


def _classify_status(status: int, body: bytes) -> HttpError:
    if status == 429:
        return HttpError(RATE_LIMIT, "HTTP 429", status, body)
    if status in (401, 402, 403):
        return HttpError(AUTH, f"HTTP {status}", status, body)
    if status == 404:
        return HttpError(NOT_FOUND, "HTTP 404", status, body)
    return HttpError(HTTP, f"HTTP {status}", status, body)


_DNS_FAILURE = ("name resolution", "name or service not known", "getaddrinfo failed",
                "nodename nor servname", "no address associated", "no such host",
                "errno -2", "errno -3", "errno 11001", "errno 11004")


def is_dns_failure(exc: HttpError) -> bool:
    """True when the request failed because the host name could not be resolved."""
    return exc.kind == NETWORK and any(m in str(exc).lower() for m in _DNS_FAILURE)

