from __future__ import annotations

import pytest
from fake import Clock, FakeBkash

from bkash import BkashClient


@pytest.fixture
def fake() -> FakeBkash:
    return FakeBkash()


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def client(fake: FakeBkash, clock: Clock) -> BkashClient:
    return BkashClient(
        app_key="test-app-key",
        app_secret="test-app-secret",
        username="sandboxTokenizedUser",
        password="test-password",
        transport=fake,
        clock=clock,
    )
