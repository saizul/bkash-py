from __future__ import annotations

from decimal import Decimal

import pytest
from fake import TIMEOUT, FakeBkash

from bkash import (
    BkashAPIError,
    BkashClient,
    BkashCustomerError,
    BkashTimeout,
    BkashValidationError,
    money,
)


@pytest.fixture
def authed(fake: FakeBkash) -> FakeBkash:
    return fake.on("auth/grant-token", "grant_ok")


def test_create_payment(client: BkashClient, authed: FakeBkash) -> None:
    authed.on("payment/create", "create_ok")
    p = client.create_payment(
        amount="2.9",
        merchant_invoice_number="test001",
        callback_url="https://shop.saizul.com/bkash/callback",
        payer_reference="01770618575",
    )
    assert p.payment_id == "TR0011NaM01uE1789885888970"
    assert p.bkash_url.startswith("https://sandbox.payment.bkash.com/")
    assert p.amount == Decimal("2.90")
    assert p.transaction_status == "Initiated"
    assert p.signature == "vwJk5FkL4i"
    req = authed.calls("payment/create")[0]
    assert req.headers["Authorization"] == "id-token-1"
    assert req.headers["X-App-Key"] == "test-app-key"
    assert authed.body() == {
        "payerReference": "01770618575",
        "callbackURL": "https://shop.saizul.com/bkash/callback",
        "amount": "2.90",
        "currency": "BDT",
        "intent": "sale",
        "merchantInvoiceNumber": "test001",
    }


def test_create_defaults_payer_reference_and_optional_fields(
    client: BkashClient, authed: FakeBkash
) -> None:
    authed.on("payment/create", "create_ok")
    client.create_payment(
        amount=100,
        merchant_invoice_number="INV-1",
        callback_url="https://a.saizul.com/cb",
        sub_merchant_name="Shop One",
        merchant_association_info="MI05MID54RF09123456789",
    )
    body = authed.body()
    assert body["payerReference"] == "INV-1"
    assert body["amount"] == "100.00"
    assert body["subMerchantName"] == "Shop One"
    assert body["merchantAssociationInfo"] == "MI05MID54RF09123456789"


def test_token_reused_across_calls(client: BkashClient, authed: FakeBkash) -> None:
    authed.on("payment/create", "create_ok", "create_ok")
    for _ in range(2):
        client.create_payment(amount=1, merchant_invoice_number="i", callback_url="https://x.io/c")
    assert len(authed.calls("auth/grant-token")) == 1


def test_create_error_is_mapped(client: BkashClient, authed: FakeBkash) -> None:
    authed.on("payment/create", "create_fail")
    with pytest.raises(BkashAPIError) as e:
        client.create_payment(amount=1, merchant_invoice_number="i", callback_url="https://x.io/c")
    assert e.value.code == "2007"
    assert e.value.internal_code == "invalid_currency"
    assert e.value.description == "Invalid currency"
    assert e.value.customer_message == "Invalid currency."


@pytest.mark.parametrize(
    "kwargs",
    [
        {"amount": 0},
        {"amount": "-5"},
        {"amount": "1.005"},
        {"amount": "abc"},
        {"merchant_invoice_number": "<script>"},
        {"merchant_invoice_number": "a&b"},
        {"merchant_invoice_number": "x" * 256},
        {"callback_url": "javascript:alert(1)"},
        {"currency": "USD"},
        {"intent": "buy"},
    ],
)
def test_create_validation(client: BkashClient, fake: FakeBkash, kwargs: dict) -> None:  # type: ignore[type-arg]
    base = {"amount": 10, "merchant_invoice_number": "INV", "callback_url": "https://x.io/c"}
    with pytest.raises(BkashValidationError):
        client.create_payment(**{**base, **kwargs})
    assert fake.requests == []  # nothing sent


def test_money() -> None:
    assert money(10) == "10.00"
    assert money("2.9") == "2.90"
    assert money(Decimal("1500.5")) == "1500.50"
    assert money(0.1) == "0.10"


def test_execute_payment(client: BkashClient, authed: FakeBkash) -> None:
    authed.on("payment/execute", "execute_ok")
    s = client.execute_payment("TR0011NaM01uE1789885888970")
    assert s.completed
    assert s.trx_id == "DIK20PG0H4"
    assert s.payer_account == "01770618575"
    assert s.max_refundable_amount == Decimal("2.90")
    assert authed.body() == {"paymentId": "TR0011NaM01uE1789885888970"}


def test_execute_customer_error(client: BkashClient, authed: FakeBkash) -> None:
    authed.on("payment/execute", "execute_wrong_pin")
    with pytest.raises(BkashCustomerError) as e:
        client.execute_payment("TR1")
    assert e.value.customer_message == "Wrong PIN"


def test_execute_or_query_timeout_completed(client: BkashClient, authed: FakeBkash) -> None:
    authed.on("payment/execute", TIMEOUT).on("query/payment", "query_completed")
    s = client.execute_or_query("TR0011NaM01uE1789885888970")
    assert s.completed and s.trx_id == "DIK20PG0H4"
    assert s.merchant_invoice_number == "test001"  # V2 query uses merchantInvoice


def test_execute_or_query_timeout_initiated(client: BkashClient, authed: FakeBkash) -> None:
    authed.on("payment/execute", TIMEOUT).on("query/payment", "query_initiated")
    s = client.execute_or_query("TR0011yCZV4Mv1789893403885")
    assert s.initiated and not s.completed


def test_execute_or_query_already_completed(client: BkashClient, authed: FakeBkash) -> None:
    authed.on("payment/execute", "execute_already").on("query/payment", "query_completed")
    assert client.execute_or_query("TR0011NaM01uE1789885888970").completed


def test_execute_or_query_other_errors_raise(client: BkashClient, authed: FakeBkash) -> None:
    authed.on("payment/execute", "execute_wrong_pin")
    with pytest.raises(BkashCustomerError):
        client.execute_or_query("TR1")
    assert authed.calls("query/payment") == []


def test_http_401_drops_token_and_retries_once(client: BkashClient, authed: FakeBkash) -> None:
    authed.on("auth/grant-token", "grant_ok")
    authed.on(
        "query/payment",
        (401, {"externalCode": "2079", "errorMessageEn": "Invalid app Token"}),
        "query_completed",
    )
    assert client.query_payment("TR1").completed
    assert len(authed.calls("auth/grant-token")) == 2


def test_non_json_response(client: BkashClient, fake: FakeBkash) -> None:
    from bkash import BkashTransportError
    from bkash.transport import Response

    def broken(req):  # type: ignore[no-untyped-def]
        return Response(502, b"<html>Bad gateway</html>")

    c = BkashClient(app_key="k", app_secret="s", username="u", password="p", transport=broken)
    with pytest.raises(BkashTransportError, match="HTTP 502"):
        c.get_token()


def test_search_transaction(client: BkashClient, authed: FakeBkash) -> None:
    authed.on("general/search-transaction", "search_ok")
    t = client.search_transaction("DIN40PHBFG")
    assert t.completed
    assert t.amount == Decimal("20.00")
    assert t.coupon_amount == Decimal("4.00")
    assert t.max_refundable_amount == Decimal("16")
    assert t.organization_account == "01770618567"
    assert authed.body() == {"trxId": "DIN40PHBFG"}


def test_refund(client: BkashClient, authed: FakeBkash) -> None:
    authed.on("refund/payment/transaction", "refund_ok")
    r = client.refund(
        payment_id="TR0011yCZV4Mv1789893403885",
        trx_id="DIK80PG0SO",
        amount=10,
        sku="PROD9024",
        reason="Wrong Product Received",
    )
    assert r.completed and r.refund_trx_id == "DIK50PG0VX"
    assert r.amount == Decimal("10.00")
    assert authed.body()["refundAmount"] == "10.00"


def test_refund_error(client: BkashClient, authed: FakeBkash) -> None:
    authed.on("refund/payment/transaction", "refund_fail")
    with pytest.raises(BkashAPIError) as e:
        client.refund(payment_id="P", trx_id="T", amount=999, sku="s", reason="r")
    assert e.value.code == "2072"
    assert e.value.description == "Refund amount not valid"


def test_refund_status(client: BkashClient, authed: FakeBkash) -> None:
    authed.on("refund/payment/status", "refund_status_ok")
    s = client.refund_status(payment_id="TR0011yCZV4Mv1789893403885", trx_id="DIK80PG0SO")
    assert [r.refund_trx_id for r in s.refunds] == ["DIK50PG0VX", "DIK90PG0TJ"]
    assert s.refunded_total == Decimal("15.00")


def test_refund_or_check_finds_new_refund_after_timeout(
    client: BkashClient, authed: FakeBkash
) -> None:
    authed.on("refund/payment/status", "refund_status_one", "refund_status_ok")
    authed.on("refund/payment/transaction", TIMEOUT)
    r = client.refund_or_check(payment_id="P", trx_id="DIK80PG0SO", amount=10, sku="s", reason="r")
    assert r.refund_trx_id == "DIK50PG0VX"


def test_refund_or_check_raises_when_not_found(client: BkashClient, authed: FakeBkash) -> None:
    authed.on("refund/payment/status", "refund_status_ok", "refund_status_ok")
    authed.on("refund/payment/transaction", TIMEOUT)
    with pytest.raises(BkashTimeout, match="10 minutes"):
        client.refund_or_check(payment_id="P", trx_id="T", amount=10, sku="s", reason="r")
