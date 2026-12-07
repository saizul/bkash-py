from __future__ import annotations

from decimal import Decimal

import pytest
from fake import TIMEOUT, FakeBkash, fixture

from bkash import (
    BkashClient,
    CallbackError,
    IpnError,
    confirm_ipn,
    handle_callback,
    is_trusted_sns_url,
    parse_callback,
    parse_ipn,
)
from bkash.callback import CANCELLED, FAILED, PAID, PENDING

PID = "TR0011NaM01uE1789885888970"
SIG = "vwJk5FkL4i"


def success_url() -> str:
    return fixture("create_ok")["successCallbackURL"]


def test_parse_callback_from_url_dict_and_querystring() -> None:
    a = parse_callback(success_url())
    b = parse_callback({"paymentID": PID, "status": "success", "signature": SIG})
    c = parse_callback(f"paymentID={PID}&status=success&signature={SIG}")
    d = parse_callback({"paymentID": [PID], "status": ["success"], "signature": [SIG]})
    assert a == b == c == d
    assert a.payment_id == PID and a.status == "success"


def test_parse_callback_errors() -> None:
    with pytest.raises(CallbackError):
        parse_callback({"status": "success"})
    with pytest.raises(CallbackError):
        parse_callback({"paymentID": PID, "status": "paid"})


def test_handle_callback_success(client: BkashClient, fake: FakeBkash) -> None:
    fake.on("auth/grant-token", "grant_ok").on("payment/execute", "execute_ok")
    out = handle_callback(client, success_url(), expected_signature=SIG, expected_payment_id=PID)
    assert out.paid and out.state == PAID
    assert out.payment is not None and out.payment.trx_id == "DIK20PG0H4"


def test_handle_callback_wrong_signature_never_executes(
    client: BkashClient, fake: FakeBkash
) -> None:
    with pytest.raises(CallbackError, match="signature"):
        handle_callback(client, success_url(), expected_signature="forged")
    with pytest.raises(CallbackError, match="paymentID"):
        handle_callback(client, success_url(), expected_payment_id="TR-other")
    assert fake.requests == []


@pytest.mark.parametrize(("status", "state"), [("failure", FAILED), ("cancel", CANCELLED)])
def test_handle_callback_failure_and_cancel(
    client: BkashClient, fake: FakeBkash, status: str, state: str
) -> None:
    out = handle_callback(client, {"paymentID": PID, "status": status, "signature": SIG})
    assert out.state == state and not out.paid
    assert fake.requests == []


def test_handle_callback_customer_error(client: BkashClient, fake: FakeBkash) -> None:
    fake.on("auth/grant-token", "grant_ok").on("payment/execute", "execute_wrong_pin")
    out = handle_callback(client, success_url())
    assert out.state == FAILED and out.message == "Wrong PIN"


def test_handle_callback_timeout_then_initiated(client: BkashClient, fake: FakeBkash) -> None:
    fake.on("auth/grant-token", "grant_ok").on("payment/execute", TIMEOUT)
    fake.on("query/payment", "query_initiated")
    assert handle_callback(client, success_url()).state == FAILED


def test_handle_callback_both_time_out(client: BkashClient, fake: FakeBkash) -> None:
    fake.on("auth/grant-token", "grant_ok").on("payment/execute", TIMEOUT)
    fake.on("query/payment", TIMEOUT)
    assert handle_callback(client, success_url()).state == PENDING


def test_parse_ipn_payment_with_string_message() -> None:
    ev = parse_ipn((__import__("json").dumps(fixture("ipn_payment"))).encode())
    assert ev.is_payment and not ev.is_subscription
    assert ev.trx_id == "DIN40PHBFG"
    assert ev.amount == Decimal("20.00")
    assert ev.merchant_invoice_number == "INV-1001"
    assert ev.transaction_type == "10002294"


def test_parse_ipn_object_message_and_subscription() -> None:
    data = fixture("ipn_payment")
    data["Message"] = __import__("json").loads(data["Message"])
    assert parse_ipn(data).trx_id == "DIN40PHBFG"
    sub = parse_ipn(fixture("ipn_subscribe"))
    assert sub.is_subscription
    assert is_trusted_sns_url(sub.subscribe_url)


def test_parse_ipn_rejects_garbage() -> None:
    with pytest.raises(IpnError):
        parse_ipn(b"not json")
    with pytest.raises(IpnError):
        parse_ipn({"hello": 1})


@pytest.mark.parametrize(
    ("url", "ok"),
    [
        ("https://sns.ap-southeast-1.amazonaws.com/?Action=ConfirmSubscription", True),
        ("http://sns.ap-southeast-1.amazonaws.com/", False),
        ("https://sns.ap-southeast-1.amazonaws.com.evil.io/", False),
        ("https://169.254.169.254/latest/meta-data", False),
        (None, False),
    ],
)
def test_trusted_sns_url(url: str | None, ok: bool) -> None:
    assert is_trusted_sns_url(url) is ok


def test_confirm_ipn(client: BkashClient, fake: FakeBkash) -> None:
    fake.on("auth/grant-token", "grant_ok").on("general/search-transaction", "search_ok")
    trx = confirm_ipn(client, parse_ipn(fixture("ipn_payment")))
    assert trx.trx_id == "DIN40PHBFG"


def test_confirm_ipn_amount_mismatch(client: BkashClient, fake: FakeBkash) -> None:
    fake.on("auth/grant-token", "grant_ok").on("general/search-transaction", "search_ok")
    data = fixture("ipn_payment")
    data["Message"] = data["Message"].replace('"20.00"', '"2000.00"')
    with pytest.raises(IpnError, match="mismatch"):
        confirm_ipn(client, parse_ipn(data))
