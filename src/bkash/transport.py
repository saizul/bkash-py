"""HTTP transport. The default uses urllib; pass your own callable to use requests/httpx,
a proxy, or a fake in tests."""

from __future__ import annotations

import socket
import urllib.error
import urllib.request
from collections.abc import Callable
from dataclasses import dataclass, field

from .errors import BkashTimeout, BkashTransportError


@dataclass(frozen=True)
class Request:
    method: str
    url: str
    headers: dict[str, str] = field(repr=False)
    body: bytes = field(repr=False)
    timeout: float


@dataclass(frozen=True)
class Response:
    status: int
    body: bytes


Transport = Callable[[Request], Response]


def urllib_transport(req: Request) -> Response:
    if not req.url.startswith("https://"):
        raise BkashTransportError(f"refusing non-HTTPS URL: {req.url}")
    r = urllib.request.Request(req.url, data=req.body, headers=req.headers, method=req.method)  # noqa: S310 (https checked above)
    try:
        with urllib.request.urlopen(r, timeout=req.timeout) as resp:  # noqa: S310 (https only)
            return Response(resp.status, resp.read())
    except urllib.error.HTTPError as exc:
        return Response(exc.code, exc.read() or b"")
    except TimeoutError as exc:
        raise BkashTimeout(f"no response from bKash within {req.timeout:g}s") from exc
    except urllib.error.URLError as exc:
        if isinstance(exc.reason, (TimeoutError, socket.timeout)):
            raise BkashTimeout(f"no response from bKash within {req.timeout:g}s") from exc
        raise BkashTransportError(f"network error: {exc.reason}") from exc
