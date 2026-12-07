# bkash-py

[![CI](https://github.com/saizul/bkash-py/actions/workflows/ci.yml/badge.svg)](https://github.com/saizul/bkash-py/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/saizul/bkash-py?sort=semver)](https://github.com/saizul/bkash-py/releases)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![Python](https://img.shields.io/badge/python-3.10%2B-blue.svg)](pyproject.toml)

**An unofficial, dependency-free Python client for bKash Tokenized Checkout (V2) that gets the easy-to-miss parts right: token caching without tripping the 2-calls-per-hour limit, the execute-timeout rule, refunds, error codes and safe callback handling.**

> **Unofficial.** This project is not made, endorsed or supported by bKash Limited. You need a bKash merchant account and API credentials (app key, app secret, username, password) issued by bKash to use it. The sandbox credentials come from bKash during onboarding.

## Why

Most bKash integrations in Bangladesh are copied PHP snippets that call Grant Token on every request. bKash blocks an app for an hour after more than two Grant/Refresh Token calls in an hour, so these integrations break under real traffic. They also tend to mark orders as paid straight from the callback URL, retry Execute after a timeout (a payment ID can be executed only once), and show raw error codes to customers.

`bkash-py` follows the [bKash developer documentation](https://developer.bka.sh/) for Tokenized Checkout V2:

- **Token management**: caches `id_token`, refreshes it at the 50-minute mark with the refresh token (valid 30 days), and refuses locally before a third Grant/Refresh call in an hour instead of getting your app blocked. Use `FileTokenStore` (or your own Redis/database store) to share tokens between worker processes.
- **All checkout endpoints**: grant token, refresh token, create payment, execute payment, query payment, search transaction, refund and refund status.
- **The timeout rule**: `execute_or_query()` calls Query Payment when Execute does not answer; `Completed` is success, `Initiated` means create a new payment. `refund_or_check()` does the same for refunds with Refund Status.
- **Typed responses**: frozen dataclasses with `Decimal` amounts (`CreatedPayment`, `PaymentStatus`, `Transaction`, `Refund`, `RefundStatus`), each keeping the raw payload.
- **Error mapping**: every documented payment and refund error code, split into `BkashAuthError`, `BkashCustomerError` (wrong PIN, insufficient balance ...), `BkashTimeout`, `BkashRateLimitError` and `BkashValidationError`, with `.description`, `.retryable`, `.already_done` and `.customer_message`.
- **Framework-agnostic callback helper**: `handle_callback()` takes Flask `request.args`, Django `request.GET`, FastAPI `request.query_params`, a dict or a URL, checks the payment ID and signature you stored at creation, executes, and returns `paid`, `failed`, `cancelled` or `pending`.
- **IPN (webhook) parsing**: `parse_ipn()` for bKash's SNS notifications, `is_trusted_sns_url()` before confirming a subscription, and `confirm_ipn()` to verify a notification with Search Transaction before trusting it.
- **Validation before sending**: positive amounts with at most two decimals, BDT only, the `^[^<>&]*$` rule and 255-character limits on references, invoice numbers, SKU and reason.
- Standard library only. Plug in `requests`/`httpx` or a proxy through the `transport` argument.

## Install

```bash
pip install git+https://github.com/saizul/bkash-py
```

Python 3.10+, no runtime dependencies. The import name is `bkash`.

## Quick start

```python
from bkash import BkashClient, FileTokenStore

client = BkashClient(
    app_key="...",            # from bKash
    app_secret="...",
    username="...",
    password="...",
    sandbox=True,             # https://tokenized.sandbox.bka.sh/v2/tokenized-checkout/
    token_store=FileTokenStore("/var/lib/myshop/bkash-token.json"),
)
# or: client = BkashClient.from_env()  # BKASH_APP_KEY, BKASH_APP_SECRET, BKASH_USERNAME, BKASH_PASSWORD

payment = client.create_payment(
    amount="2.90",
    merchant_invoice_number="test001",
    callback_url="https://shop.saizul.com/bkash/callback",
    payer_reference="01770618575",   # optional: pre-fills the wallet number
)
# store payment.payment_id and payment.signature with the order, then redirect:
print(payment.bkash_url)
```

### The callback

bKash sends the customer back to `callback_url?paymentID=...&status=success|failure|cancel&signature=...`. The callback alone is not proof of payment; `handle_callback` executes the payment and falls back to Query Payment when Execute times out:

```python
from bkash import handle_callback

# Flask
@app.get("/bkash/callback")
def bkash_callback():
    order = Order.by_payment_id(request.args.get("paymentID"))
    outcome = handle_callback(
        client,
        request.args,                       # Django: request.GET, FastAPI: request.query_params
        expected_payment_id=order.bkash_payment_id,
        expected_signature=order.bkash_signature,
    )
    if outcome.paid:
        order.mark_paid(trx_id=outcome.payment.trx_id, amount=outcome.payment.amount)
        return redirect("/thank-you")
    if outcome.state == "pending":
        return render("checking.html")      # query again later; do not create a new payment yet
    return render("failed.html", message=outcome.message)
```

Real output against the documented sandbox responses (Execute timed out, Query returned `Completed`):

```text
>>> outcome = handle_callback(client, payment.success_callback_url, expected_signature=payment.signature)
>>> outcome.state, outcome.payment.trx_id, outcome.payment.amount
('paid', 'DIK20PG0H4', Decimal('2.90'))
>>> handle_callback(client, payment.success_callback_url, expected_signature="forged")
bkash.callback.CallbackError: callback signature does not match the payment
```

### Query, search, refund

```python
status = client.query_payment("TR0011NaM01uE1789885888970")
status.transaction_status, status.trx_id          # ('Completed', 'DIK20PG0H4')

trx = client.search_transaction("DIN40PHBFG")
trx.amount, trx.coupon_amount, trx.max_refundable_amount
# (Decimal('20.00'), Decimal('4.00'), Decimal('16'))

refund = client.refund(payment_id="TR0011yCZV4Mv1789893403885", trx_id="DIK80PG0SO",
                       amount=10, sku="PROD9024", reason="Wrong Product Received")
refund.refund_trx_id, refund.status               # ('DIK50PG0VX', 'Completed')

client.refund_status(payment_id="TR0011yCZV4Mv1789893403885", trx_id="DIK80PG0SO").refunded_total
# Decimal('15.00')
```

### Errors

```python
from bkash import BkashAPIError, BkashCustomerError, BkashTimeout

try:
    client.refund(payment_id=pid, trx_id=trx, amount=500, sku="SKU1", reason="Customer returned")
except BkashCustomerError as e:     # wrong PIN, insufficient balance, OTP expired ...
    show(e.customer_message)
except BkashTimeout:                # unknown outcome: check refund_status before retrying
    ...
except BkashAPIError as e:
    log.warning("bKash %s (%s): %s", e.code, e.internal_code, e.description)
```

```text
BkashAPIError('[2072] Refund amount not valid')   e.code='2072'  e.description='Refund amount not valid'
```

### IPN (Instant Payment Notification)

```python
from bkash import confirm_ipn, is_trusted_sns_url, parse_ipn

event = parse_ipn(request.body)
if event.is_subscription and is_trusted_sns_url(event.subscribe_url):
    urllib.request.urlopen(event.subscribe_url)      # confirm once
elif event.is_payment:
    trx = confirm_ipn(client, event)                 # Search Transaction + amount check
    Order.by_invoice(event.merchant_invoice_number).mark_paid(trx.trx_id)
```

The SNS message signature is not verified (that needs an X.509 library); `confirm_ipn` checks the transaction with bKash instead.

### Command line (sandbox testing)

```bash
export BKASH_APP_KEY=... BKASH_APP_SECRET=... BKASH_USERNAME=... BKASH_PASSWORD=...
python -m bkash create --amount 10 --invoice TEST-1 --callback https://shop.saizul.com/cb
python -m bkash execute TR0011...      # with the query fallback
python -m bkash query TR0011...
python -m bkash search DIK20PG0H4
python -m bkash refund-status TR0011... DIK20PG0H4
```

Tokens are cached in `~/.cache/bkash-py/token.json` (mode 0600) so repeated runs stay within the hourly limit.

## Base URLs

| Environment | Base URL |
| --- | --- |
| Sandbox | `https://tokenized.sandbox.bka.sh/v2/tokenized-checkout/` (from the bKash V2 docs) |
| Production | `https://tokenized.pay.bka.sh/v2/tokenized-checkout/` (default for `sandbox=False`) |

bKash sends the live base URL with your production credentials. If yours differs, pass `base_url=`. The older `v1.2.0-beta` API (different paths and `paymentID` field names) is not targeted, though response parsing accepts both spellings.

## What is not covered yet

- Agreement (tokenized with agreement) and auth & capture endpoints
- An async client
- SNS signature verification for IPN

Pull requests welcome; see the good first issues in [CONTRIBUTING.md](CONTRIBUTING.md).

## Testing

```bash
pip install -e ".[dev]"
pytest
```

All tests use a scripted fake transport with responses copied from the bKash documentation. Nothing touches the network and no credentials are needed.

## Contributing

Issues and pull requests are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md). Security reports: [SECURITY.md](SECURITY.md).

## License

MIT, [Saizul Amin](https://saizul.com/). bKash is a trademark of bKash Limited; this project is not affiliated with it.
