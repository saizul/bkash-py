"""A scripted fake of the bKash API used as the client's transport."""

from __future__ import annotations

import json
from collections import defaultdict, deque
from pathlib import Path
from typing import Any

from bkash.errors import BkashTimeout
from bkash.transport import Request, Response

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(name: str) -> dict[str, Any]:
    return json.loads((FIXTURES / f"{name}.json").read_text())


class FakeBkash:
    """Queue responses per endpoint suffix; each call pops the next one.

    A queued value can be a fixture name, a dict, a (status, dict) tuple or an exception.
    """

    def __init__(self) -> None:
        self.queues: dict[str, deque[Any]] = defaultdict(deque)
        self.requests: list[Request] = []

    def on(self, path: str, *responses: Any) -> FakeBkash:
        self.queues[path].extend(responses)
        return self

    def __call__(self, req: Request) -> Response:
        self.requests.append(req)
        path = next((p for p in self.queues if req.url.endswith(p)), None)
        if path is None or not self.queues[path]:
            raise AssertionError(f"unexpected request to {req.url}")
        item = self.queues[path].popleft()
        if isinstance(item, BaseException):
            raise item
        status = 200
        if isinstance(item, tuple):
            status, item = item
        if isinstance(item, str):
            item = fixture(item)
        return Response(status, json.dumps(item).encode())

    def calls(self, path: str) -> list[Request]:
        return [r for r in self.requests if r.url.endswith(path)]

    def body(self, i: int = -1) -> dict[str, Any]:
        return json.loads(self.requests[i].body)


class Clock:
    def __init__(self, now: float = 1_790_000_000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


TIMEOUT = BkashTimeout("no response from bKash within 30s")
