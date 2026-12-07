"""Where tokens are kept between calls.

bKash allows Grant/Refresh Token at most twice per hour and blocks the app for an hour when
that is exceeded, so a process that restarts often, or several worker processes, should
share one store (``FileTokenStore`` or your own Redis/database-backed class).
"""

from __future__ import annotations

import json
import os
import tempfile
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from .models import Token


@dataclass
class TokenState:
    token: Token | None = None
    auth_calls: list[float] = field(default_factory=list)


class TokenStore(Protocol):
    def load(self) -> TokenState: ...

    def save(self, state: TokenState) -> None: ...


class MemoryTokenStore:
    """Per-process store (the default)."""

    def __init__(self) -> None:
        self._state = TokenState()
        self._lock = threading.Lock()

    def load(self) -> TokenState:
        with self._lock:
            return TokenState(self._state.token, list(self._state.auth_calls))

    def save(self, state: TokenState) -> None:
        with self._lock:
            self._state = TokenState(state.token, list(state.auth_calls))


class FileTokenStore:
    """JSON file store, written atomically with 0600 permissions. The file contains live
    tokens: keep it outside the web root and out of version control."""

    def __init__(self, path: str | os.PathLike[str]) -> None:
        self.path = Path(path)

    def load(self) -> TokenState:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return TokenState()
        token = None
        if isinstance(data.get("token"), dict):
            try:
                token = Token.from_dict(data["token"])
            except (KeyError, TypeError, ValueError):
                token = None
        calls = [float(x) for x in data.get("auth_calls", []) if isinstance(x, (int, float))]
        return TokenState(token, calls)

    def save(self, state: TokenState) -> None:
        payload = {
            "token": state.token.to_dict() if state.token else None,
            "auth_calls": state.auth_calls,
        }
        self.path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=self.path.parent, prefix=".bkash-token-")
        try:
            os.chmod(tmp, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(payload, f)
            os.replace(tmp, self.path)
        except BaseException:
            Path(tmp).unlink(missing_ok=True)
            raise
