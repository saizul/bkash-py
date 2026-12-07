"""Framework-agnostic helpers for the customer redirect back from bKash.

bKash sends the customer to ``callbackURL?paymentID=...&status=success|failure|cancel
&signature=...``. A callback only means it is time to call Execute Payment: never mark an
order as paid from the callback alone.

Flask:   handle_callback(client, request.args, expected_signature=order.bkash_signature)
Django:  handle_callback(client, request.GET, ...)
FastAPI: handle_callback(client, request.query_params, ...)
"""

from __future__ import annotations

import hmac
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import parse_qs, urlparse

from .errors import BkashAPIError, BkashCustomerError, BkashError
from .models import PaymentStatus

SUCCESS, FAILURE, CANCEL = "success", "failure", "cancel"

PAID, FAILED, CANCELLED, PENDING = "paid", "failed", "cancelled", "pending"


class CallbackError(BkashError):
    """The callback parameters are missing, malformed or do not match the payment."""


@dataclass(frozen=True)
class Callback:
    payment_id: str
    status: str
    signature: str | None


def _first(v: Any) -> str | None:
    if isinstance(v, (list, tuple)):
        v = v[0] if v else None
    return None if v is None else str(v)


def parse_callback(params: Mapping[str, Any] | str) -> Callback:
    """Parse the callback query. Accepts a mapping (``request.args``, ``request.GET``,
    ``request.query_params``, a dict of lists from ``parse_qs``), a query string or a full
    URL."""
    if isinstance(params, str):
        query = urlparse(params).query if "://" in params or params.startswith("/") else params
        params = parse_qs(query.lstrip("?"))
    get = params.get
    payment_id = _first(get("paymentID")) or _first(get("paymentId")) or _first(get("payment_id"))
    status = (_first(get("status")) or "").strip().lower()
    signature = _first(get("signature"))
    if not payment_id:
        raise CallbackError("callback has no paymentID")
    if status == "cancelled":
        status = CANCEL
    if status not in (SUCCESS, FAILURE, CANCEL):
        raise CallbackError(f"unknown callback status: {status!r}")
    return Callback(payment_id, status, signature)


def verify_callback(
    cb: Callback, *, expected_signature: str | None = None, expected_payment_id: str | None = None
) -> None:
    """Check the callback belongs to the payment you created. ``expected_signature`` is
    ``CreatedPayment.signature``, stored with the order when the payment was created."""
    if expected_payment_id is not None and not hmac.compare_digest(
        cb.payment_id.encode(), expected_payment_id.encode()
    ):
        raise CallbackError("callback paymentID does not match the order")
    if expected_signature is not None and not hmac.compare_digest(
        (cb.signature or "").encode(), expected_signature.encode()
    ):
        raise CallbackError("callback signature does not match the payment")


@dataclass(frozen=True)
class CallbackOutcome:
    """What to do with the order. ``state`` is paid, failed, cancelled or pending."""

    state: str
    payment_id: str
    payment: PaymentStatus | None
    message: str

    @property
    def paid(self) -> bool:
        return self.state == PAID


def handle_callback(
    client: Any,
    params: Mapping[str, Any] | str,
    *,
    expected_signature: str | None = None,
    expected_payment_id: str | None = None,
) -> CallbackOutcome:
    """Parse and verify the callback, execute on success (with the query fallback) and
    return a decision. ``client`` is a ``BkashClient``.

    - ``paid``: ``payment.trx_id`` is the bKash transaction ID; fulfil the order.
    - ``failed`` / ``cancelled``: show ``message`` and offer to pay again (create a new
      payment; a payment ID cannot be reused).
    - ``pending``: bKash did not give a final answer; query again later before deciding.
    """
    cb = parse_callback(params)
    verify_callback(
        cb, expected_signature=expected_signature, expected_payment_id=expected_payment_id
    )
    if cb.status == CANCEL:
        return CallbackOutcome(CANCELLED, cb.payment_id, None, "Payment was cancelled.")
    if cb.status == FAILURE:
        return CallbackOutcome(FAILED, cb.payment_id, None, "Payment failed on the bKash page.")
    try:
        status: PaymentStatus = client.execute_or_query(cb.payment_id)
    except BkashCustomerError as exc:
        return CallbackOutcome(FAILED, cb.payment_id, None, exc.customer_message)
    except BkashAPIError as exc:
        return CallbackOutcome(FAILED, cb.payment_id, None, exc.customer_message)
    except BkashError as exc:  # timeout on both execute and query
        return CallbackOutcome(PENDING, cb.payment_id, None, str(exc))
    if status.completed:
        return CallbackOutcome(PAID, cb.payment_id, status, "Payment completed.")
    if status.initiated:
        return CallbackOutcome(
            FAILED, cb.payment_id, status, "Payment was not completed. Please try again."
        )
    return CallbackOutcome(
        PENDING, cb.payment_id, status, f"Payment status is {status.transaction_status!r}."
    )
