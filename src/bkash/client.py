"""bKash Tokenized Checkout V2 client.

API reference: https://developer.bka.sh/ (Tokenized Payment, V2).
"""

from __future__ import annotations

import json
import os
import re
import threading
import time
from collections.abc import Callable
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from typing import Any
from urllib.parse import urlparse

from .errors import (
    BkashAPIError,
    BkashAuthError,
    BkashError,
    BkashRateLimitError,
    BkashTimeout,
    BkashTransportError,
    BkashValidationError,
    error_from_payload,
)
from .models import CreatedPayment, PaymentStatus, Refund, RefundStatus, Token, Transaction
from .store import MemoryTokenStore, TokenState, TokenStore
from .transport import Request, Transport, urllib_transport

SANDBOX_URL = "https://tokenized.sandbox.bka.sh/v2/tokenized-checkout/"
# bKash gives the live base URL together with production credentials. This is the V2
# pattern of the production host; pass base_url= if your onboarding documents differ.
PRODUCTION_URL = "https://tokenized.pay.bka.sh/v2/tokenized-checkout/"

PATHS = {
    "grant": "auth/grant-token",
    "refresh": "auth/refresh-token",
    "create": "payment/create",
    "execute": "payment/execute",
    "query": "query/payment",
    "search": "general/search-transaction",
    "refund": "refund/payment/transaction",
    "refund_status": "refund/payment/status",
}

_SAFE_TEXT = re.compile(r"^[^<>&]*$")
_MAX_AMOUNT = Decimal("10000000")


def money(value: Decimal | int | float | str) -> str:
    """Validate an amount and format it with two decimals, as bKash expects."""
    if isinstance(value, float):
        value = repr(value)
    try:
        d = Decimal(str(value).strip())
    except InvalidOperation:
        raise BkashValidationError(f"invalid amount: {value!r}") from None
    if not d.is_finite() or d <= 0:
        raise BkashValidationError(f"amount must be positive: {value!r}")
    if d != d.quantize(Decimal("0.01")):
        raise BkashValidationError(f"amount has more than two decimals: {value!r}")
    if d > _MAX_AMOUNT:
        raise BkashValidationError(f"amount too large: {value!r}")
    return str(d.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _text(name: str, value: str, max_len: int = 255, required: bool = True) -> str:
    if value is None or (required and not str(value).strip()):
        raise BkashValidationError(f"{name} is required")
    value = str(value)
    if len(value) > max_len:
        raise BkashValidationError(f"{name} is longer than {max_len} characters")
    if not _SAFE_TEXT.match(value):
        raise BkashValidationError(f"{name} must not contain <, > or &")
    return value


def _url(name: str, value: str) -> str:
    u = urlparse(value)
    if u.scheme not in ("https", "http") or not u.netloc:
        raise BkashValidationError(f"{name} must be an absolute http(s) URL")
    return value


class BkashClient:
    """Client for one merchant app.

    >>> client = BkashClient(app_key="...", app_secret="...", username="...", password="...")
    >>> p = client.create_payment(amount="250", merchant_invoice_number="INV-1001",
    ...                           callback_url="https://shop.example/bkash/callback")
    >>> p.bkash_url  # redirect the customer here
    """

    def __init__(
        self,
        *,
        app_key: str,
        app_secret: str,
        username: str,
        password: str,
        sandbox: bool = True,
        base_url: str | None = None,
        timeout: float = 30.0,
        transport: Transport | None = None,
        token_store: TokenStore | None = None,
        max_token_calls_per_hour: int = 2,
        clock: Callable[[], float] = time.time,
    ) -> None:
        for k, v in (
            ("app_key", app_key),
            ("app_secret", app_secret),
            ("username", username),
            ("password", password),
        ):
            if not v:
                raise BkashValidationError(f"{k} is required")
        self.app_key = app_key
        self._app_secret = app_secret
        self._username = username
        self._password = password
        self.sandbox = sandbox
        url = base_url or (SANDBOX_URL if sandbox else PRODUCTION_URL)
        self.base_url = url if url.endswith("/") else url + "/"
        self.timeout = timeout
        self._transport = transport or urllib_transport
        self.token_store: TokenStore = token_store or MemoryTokenStore()
        self.max_token_calls_per_hour = max_token_calls_per_hour
        self._clock = clock
        self._lock = threading.RLock()

    def __repr__(self) -> str:
        return f"BkashClient(app_key={self.app_key[:4]}..., base_url={self.base_url!r})"

    @classmethod
    def from_env(cls, prefix: str = "BKASH_", **kwargs: Any) -> BkashClient:
        """Build a client from BKASH_APP_KEY, BKASH_APP_SECRET, BKASH_USERNAME,
        BKASH_PASSWORD, and optional BKASH_SANDBOX (default true) and BKASH_BASE_URL."""
        env = os.environ
        missing = [
            prefix + k
            for k in ("APP_KEY", "APP_SECRET", "USERNAME", "PASSWORD")
            if not env.get(prefix + k)
        ]
        if missing:
            raise BkashValidationError("missing environment variables: " + ", ".join(missing))
        sandbox = env.get(prefix + "SANDBOX", "true").strip().lower() not in ("0", "false", "no")
        return cls(
            app_key=env[prefix + "APP_KEY"],
            app_secret=env[prefix + "APP_SECRET"],
            username=env[prefix + "USERNAME"],
            password=env[prefix + "PASSWORD"],
            sandbox=sandbox,
            base_url=env.get(prefix + "BASE_URL") or None,
            **kwargs,
        )

    # ------------------------------------------------------------------ HTTP

    def _post(self, key: str, body: dict[str, Any], headers: dict[str, str]) -> dict[str, Any]:
        h = {"Content-Type": "application/json", "Accept": "application/json", **headers}
        req = Request(
            "POST",
            self.base_url + PATHS[key],
            h,
            json.dumps(body, separators=(",", ":")).encode(),
            self.timeout,
        )
        resp = self._transport(req)
        try:
            data = json.loads(resp.body.decode("utf-8") or "{}")
        except (UnicodeDecodeError, ValueError) as exc:
            raise BkashTransportError(
                f"bKash returned a non-JSON response (HTTP {resp.status})", http_status=resp.status
            ) from exc
        if not isinstance(data, dict):
            raise BkashTransportError("bKash returned an unexpected JSON shape")
        status_code = data.get("statusCode")
        if (
            resp.status >= 400
            or data.get("externalCode")
            or data.get("errorCode")
            or (status_code is not None and str(status_code) != "0000")
        ):
            raise error_from_payload(data, resp.status)
        return data

    def _authed(self, key: str, body: dict[str, Any]) -> dict[str, Any]:
        token = self.get_token()
        try:
            return self._post(key, body, {"Authorization": token, "X-App-Key": self.app_key})
        except BkashAuthError as exc:
            if exc.http_status != 401:
                raise
            # The cached token was rejected (revoked or clock skew): drop it and retry once.
            with self._lock:
                state = self.token_store.load()
                state.token = None
                self.token_store.save(state)
            token = self.get_token()
            return self._post(key, body, {"Authorization": token, "X-App-Key": self.app_key})

    # ---------------------------------------------------------------- tokens

    def _cred_headers(self) -> dict[str, str]:
        return {"username": self._username, "password": self._password}

    def _note_auth_call(self, state: TokenState) -> None:
        now = self._clock()
        state.auth_calls = [t for t in state.auth_calls if now - t < 3600]
        if len(state.auth_calls) >= self.max_token_calls_per_hour:
            wait = int(3600 - (now - min(state.auth_calls))) + 1
            raise BkashRateLimitError(
                f"bKash allows {self.max_token_calls_per_hour} grant/refresh token calls per hour "
                f"and blocks the app for an hour after that; next call allowed in {wait}s"
            )
        state.auth_calls.append(now)

    def grant_token(self) -> Token:
        """Call Grant Token and store the result. Prefer ``get_token()``, which reuses and
        refreshes tokens; calling this directly counts against the 2-per-hour limit."""
        with self._lock:
            state = self.token_store.load()
            self._note_auth_call(state)
            self.token_store.save(state)
            data = self._post(
                "grant",
                {"app_key": self.app_key, "app_secret": self._app_secret},
                self._cred_headers(),
            )
            state.token = Token.from_response(data, self._clock())
            self.token_store.save(state)
            return state.token

    def refresh_token(self) -> Token:
        """Call Refresh Token with the stored refresh token."""
        with self._lock:
            state = self.token_store.load()
            if state.token is None or not state.token.refresh_token:
                raise BkashAuthError("no refresh token stored; call grant_token() first")
            self._note_auth_call(state)
            self.token_store.save(state)
            data = self._post(
                "refresh",
                {
                    "app_key": self.app_key,
                    "app_secret": self._app_secret,
                    "refresh_token": state.token.refresh_token,
                },
                self._cred_headers(),
            )
            old = state.token
            new = Token.from_response(data, self._clock())
            if not new.refresh_token:
                new = Token(new.id_token, old.refresh_token, new.expires_at, old.refresh_expires_at)
            state.token = new
            self.token_store.save(state)
            return new

    def get_token(self) -> str:
        """A valid id_token: cached, refreshed after ~50 minutes, or newly granted."""
        with self._lock:
            now = self._clock()
            state = self.token_store.load()
            tok = state.token
            if tok is not None and tok.is_valid(now) and not tok.needs_refresh(now):
                return tok.id_token
            if tok is not None and tok.can_refresh(now):
                try:
                    return self.refresh_token().id_token
                except BkashRateLimitError:
                    if tok.is_valid(now):
                        return tok.id_token
                    raise
                except BkashAuthError:
                    pass  # refresh token rejected: fall through to a new grant
                except (BkashTimeout, BkashTransportError):
                    if tok.is_valid(now):
                        return tok.id_token
                    raise
            elif tok is not None and tok.is_valid(now):
                # refresh token expired; keep using the id_token until it runs out
                return tok.id_token
            return self.grant_token().id_token

    # -------------------------------------------------------------- payments

    def create_payment(
        self,
        *,
        amount: Decimal | int | float | str,
        merchant_invoice_number: str,
        callback_url: str,
        payer_reference: str | None = None,
        currency: str = "BDT",
        intent: str = "sale",
        sub_merchant_name: str | None = None,
        merchant_association_info: str | None = None,
        extra: dict[str, Any] | None = None,
    ) -> CreatedPayment:
        """Create a payment and return it; redirect the customer to ``.bkash_url``.

        ``payer_reference`` defaults to the invoice number. Pass the customer's wallet number
        to pre-fill it on the bKash page. ``paymentId`` is valid for 24 hours and can be
        executed once.
        """
        if currency != "BDT":
            raise BkashValidationError("bKash only supports currency BDT")
        if intent not in ("sale", "authorization"):
            raise BkashValidationError("intent must be 'sale' or 'authorization'")
        body: dict[str, Any] = {
            "payerReference": _text("payer_reference", payer_reference or merchant_invoice_number),
            "callbackURL": _url("callback_url", callback_url),
            "amount": money(amount),
            "currency": currency,
            "intent": intent,
            "merchantInvoiceNumber": _text("merchant_invoice_number", merchant_invoice_number),
        }
        if sub_merchant_name:
            body["subMerchantName"] = _text("sub_merchant_name", sub_merchant_name, 80)
        if merchant_association_info:
            body["merchantAssociationInfo"] = _text(
                "merchant_association_info", merchant_association_info
            )
        if extra:
            body.update(extra)
        created = CreatedPayment.from_dict(self._authed("create", body))
        if not created.payment_id or not created.bkash_url:
            raise BkashAPIError(
                "create payment response has no paymentId/bkashURL", raw=created.raw
            )
        return created

    def execute_payment(self, payment_id: str) -> PaymentStatus:
        """Execute after the success callback. A payment ID can be executed only once."""
        return PaymentStatus.from_dict(
            self._authed("execute", {"paymentId": _text("payment_id", payment_id)})
        )

    def query_payment(self, payment_id: str) -> PaymentStatus:
        return PaymentStatus.from_dict(
            self._authed("query", {"paymentId": _text("payment_id", payment_id)})
        )

    def execute_or_query(self, payment_id: str) -> PaymentStatus:
        """Execute, following bKash's rule for missing responses.

        If Execute times out or fails in transit, or bKash says the payment was already
        completed, call Query Payment instead. Check the result: ``.completed`` means paid;
        ``.initiated`` means the customer did not finish and you should create a new payment.
        Never execute the same payment ID twice.
        """
        try:
            return self.execute_payment(payment_id)
        except (BkashTimeout, BkashTransportError):
            return self.query_payment(payment_id)
        except BkashAPIError as exc:
            if exc.already_done or exc.retryable:
                return self.query_payment(payment_id)
            raise

    def search_transaction(self, trx_id: str) -> Transaction:
        return Transaction.from_dict(self._authed("search", {"trxId": _text("trx_id", trx_id)}))

    # --------------------------------------------------------------- refunds

    def refund(
        self,
        *,
        payment_id: str,
        trx_id: str,
        amount: Decimal | int | float | str,
        sku: str,
        reason: str,
    ) -> Refund:
        """Full or partial refund (up to 10 per transaction, within 60 days, at most
        ``max_refundable_amount``). bKash rejects a duplicate refund within 10 minutes."""
        body = {
            "paymentId": _text("payment_id", payment_id),
            "trxId": _text("trx_id", trx_id),
            "refundAmount": money(amount),
            "sku": _text("sku", sku),
            "reason": _text("reason", reason),
        }
        return Refund.from_dict(self._authed("refund", body))

    def refund_status(self, *, payment_id: str, trx_id: str) -> RefundStatus:
        body = {"paymentId": _text("payment_id", payment_id), "trxId": _text("trx_id", trx_id)}
        return RefundStatus.from_dict(self._authed("refund_status", body))

    def refund_or_check(
        self,
        *,
        payment_id: str,
        trx_id: str,
        amount: Decimal | int | float | str,
        sku: str,
        reason: str,
    ) -> Refund:
        """Refund, following bKash's rule for missing responses: on a timeout, look at Refund
        Status and return the new completed refund of this amount if there is one. Raises
        ``BkashTimeout`` when no such refund shows up, so you can retry after 10 minutes."""
        try:
            before = {
                r.refund_trx_id
                for r in self.refund_status(payment_id=payment_id, trx_id=trx_id).refunds
            }
        except BkashError:
            before = set()
        want = Decimal(money(amount))
        try:
            return self.refund(
                payment_id=payment_id, trx_id=trx_id, amount=amount, sku=sku, reason=reason
            )
        except (BkashTimeout, BkashTransportError) as exc:
            status = self.refund_status(payment_id=payment_id, trx_id=trx_id)
            for r in status.refunds:
                if r.refund_trx_id not in before and r.completed and r.amount == want:
                    return r
            raise BkashTimeout(
                "refund did not answer and no matching refund is listed yet; check again "
                "before retrying (bKash blocks duplicate refunds for 10 minutes)"
            ) from exc
