from __future__ import annotations

import runpy
import sys

import pytest

from bkash import ERROR_CODES, BkashAuthError, BkashCustomerError
from bkash.errors import error_from_payload


def test_error_table_has_payment_and_refund_codes() -> None:
    assert ERROR_CODES["2062"] == "The payment has already been completed"
    assert ERROR_CODES["2072"] == "Refund amount not valid"
    assert ERROR_CODES["503"].startswith("System is undergoing maintenance")


def test_error_classes() -> None:
    assert isinstance(error_from_payload({"externalCode": "2014"}), BkashCustomerError)
    assert isinstance(
        error_from_payload({"statusCode": "9999", "statusMessage": "x"}), BkashAuthError
    )
    e = error_from_payload({"externalCode": "503"})
    assert e.retryable and e.message.startswith("System is undergoing")
    e = error_from_payload({"externalCode": "2117"})
    assert e.already_done
    # legacy v1.2 shape
    e = error_from_payload({"errorCode": "2023", "errorMessage": "Insufficient Balance"})
    assert e.code == "2023" and isinstance(e, BkashCustomerError)


def test_cli_help(capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(sys, "argv", ["bkash", "--help"])
    with pytest.raises(SystemExit) as e:
        runpy.run_module("bkash", run_name="__main__")
    assert e.value.code == 0
    assert "BKASH_APP_KEY" in capsys.readouterr().out


def test_cli_missing_env(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    for k in ("APP_KEY", "APP_SECRET", "USERNAME", "PASSWORD"):
        monkeypatch.delenv("BKASH_" + k, raising=False)
    monkeypatch.setattr(sys, "argv", ["bkash", "query", "TR1"])
    with pytest.raises(SystemExit) as e:
        runpy.run_module("bkash", run_name="__main__")
    assert e.value.code == 1
    assert "missing environment variables" in capsys.readouterr().err
