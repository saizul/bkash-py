from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import pytest
from fake import TIMEOUT, Clock, FakeBkash

from bkash import (
    PRODUCTION_URL,
    SANDBOX_URL,
    BkashAuthError,
    BkashClient,
    BkashRateLimitError,
    BkashValidationError,
    FileTokenStore,
)


def test_grant_sends_credentials_in_headers_and_body(client: BkashClient, fake: FakeBkash) -> None:
    fake.on("auth/grant-token", "grant_ok")
    assert client.get_token() == "id-token-1"
    req = fake.requests[0]
    assert req.url == SANDBOX_URL + "auth/grant-token"
    assert req.headers["username"] == "sandboxTokenizedUser"
    assert req.headers["password"] == "test-password"
    assert json.loads(req.body) == {"app_key": "test-app-key", "app_secret": "test-app-secret"}


def test_token_is_cached(client: BkashClient, fake: FakeBkash, clock: Clock) -> None:
    fake.on("auth/grant-token", "grant_ok")
    client.get_token()
    clock.advance(45 * 60)
    assert client.get_token() == "id-token-1"
    assert len(fake.requests) == 1


def test_refresh_after_50_minutes(client: BkashClient, fake: FakeBkash, clock: Clock) -> None:
    fake.on("auth/grant-token", "grant_ok").on("auth/refresh-token", "refresh_ok")
    client.get_token()
    clock.advance(51 * 60)
    assert client.get_token() == "id-token-2"
    body = json.loads(fake.calls("auth/refresh-token")[0].body)
    assert body["refresh_token"] == "refresh-token-1"
    assert body["app_secret"] == "test-app-secret"


def test_rate_guard_blocks_third_call_in_an_hour(
    client: BkashClient, fake: FakeBkash, clock: Clock
) -> None:
    fake.on("auth/grant-token", "grant_ok", "grant_ok")
    client.grant_token()
    client.grant_token()
    with pytest.raises(BkashRateLimitError, match="next call allowed"):
        client.grant_token()
    assert len(fake.requests) == 2
    clock.advance(3601)
    fake.on("auth/grant-token", "grant_ok")
    client.grant_token()


def test_rate_guard_keeps_valid_token(client: BkashClient, fake: FakeBkash, clock: Clock) -> None:
    fake.on("auth/grant-token", "grant_ok", "grant_ok")
    client.grant_token()
    client.grant_token()
    clock.advance(52 * 60)  # wants refresh, but the hourly budget is spent
    assert client.get_token() == "id-token-1"


def test_refresh_rejected_falls_back_to_grant(
    client: BkashClient, fake: FakeBkash, clock: Clock
) -> None:
    fake.on("auth/grant-token", "grant_ok")
    client.get_token()
    clock.advance(3601)  # new hour, token expired
    fake.on("auth/refresh-token", "grant_fail").on("auth/grant-token", "grant_ok")
    assert client.get_token() == "id-token-1"
    assert len(fake.calls("auth/grant-token")) == 2


def test_refresh_timeout_uses_still_valid_token(
    client: BkashClient, fake: FakeBkash, clock: Clock
) -> None:
    fake.on("auth/grant-token", "grant_ok")
    client.get_token()
    clock.advance(52 * 60)
    fake.on("auth/refresh-token", TIMEOUT)
    assert client.get_token() == "id-token-1"


def test_bad_credentials(client: BkashClient, fake: FakeBkash) -> None:
    fake.on("auth/grant-token", "grant_fail")
    with pytest.raises(BkashAuthError) as e:
        client.get_token()
    assert e.value.code == "9999"
    assert "Invalid or unrecognized access credentials" in e.value.message


def test_file_store_shares_tokens_between_clients(tmp_path: Path, clock: Clock) -> None:
    path = tmp_path / "cache" / "token.json"
    fake = FakeBkash().on("auth/grant-token", "grant_ok")
    kw = {"app_key": "k", "app_secret": "s", "username": "u", "password": "p", "clock": clock}
    a = BkashClient(**kw, transport=fake, token_store=FileTokenStore(path))  # type: ignore[arg-type]
    assert a.get_token() == "id-token-1"
    b = BkashClient(**kw, transport=fake, token_store=FileTokenStore(path))  # type: ignore[arg-type]
    assert b.get_token() == "id-token-1"
    assert len(fake.requests) == 1
    if os.name == "posix":
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
    data = json.loads(path.read_text())
    assert len(data["auth_calls"]) == 1


def test_file_store_ignores_corrupt_file(tmp_path: Path) -> None:
    p = tmp_path / "t.json"
    p.write_text("{not json")
    assert FileTokenStore(p).load().token is None


def test_secrets_not_in_repr(client: BkashClient, fake: FakeBkash) -> None:
    fake.on("auth/grant-token", "grant_ok")
    token = client.grant_token()
    assert "test-app-secret" not in repr(client)
    assert "test-password" not in repr(client)
    assert "id-token-1" not in repr(token)


def test_base_urls() -> None:
    kw = {"app_key": "k", "app_secret": "s", "username": "u", "password": "p"}
    assert BkashClient(**kw).base_url == SANDBOX_URL  # type: ignore[arg-type]
    assert BkashClient(**kw, sandbox=False).base_url == PRODUCTION_URL  # type: ignore[arg-type]
    c = BkashClient(**kw, base_url="https://bkash.internal/v2/tokenized-checkout")  # type: ignore[arg-type]
    assert c.base_url.endswith("/")


def test_missing_credentials() -> None:
    with pytest.raises(BkashValidationError):
        BkashClient(app_key="", app_secret="s", username="u", password="p")


def test_from_env(monkeypatch: pytest.MonkeyPatch) -> None:
    for k in ("APP_KEY", "APP_SECRET", "USERNAME", "PASSWORD"):
        monkeypatch.setenv("BKASH_" + k, "x")
    monkeypatch.setenv("BKASH_SANDBOX", "false")
    assert BkashClient.from_env().base_url == PRODUCTION_URL
    monkeypatch.delenv("BKASH_PASSWORD")
    with pytest.raises(BkashValidationError, match="BKASH_PASSWORD"):
        BkashClient.from_env()
