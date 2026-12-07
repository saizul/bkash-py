"""Instant Payment Notification (IPN) payloads.

bKash delivers IPN through Amazon SNS. This module parses the payload; it does not verify
the SNS signature (that needs an X.509/RSA library). Treat a notification as a hint and
confirm it with ``confirm_ipn`` (Search Transaction) before changing an order.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any
from urllib.parse import urlparse

from .errors import BkashError
from .models import Transaction, _dec

_SNS_HOST = re.compile(r"^sns\.[a-z0-9-]+\.amazonaws\.com(\.cn)?$")


class IpnError(BkashError):
    """The body is not a bKash/SNS notification."""


@dataclass(frozen=True)
class IpnEvent:
    type: str
    message_id: str | None
    topic_arn: str | None
    subscribe_url: str | None = None
    trx_id: str | None = None
    status: str | None = None
    amount: Decimal | None = None
    currency: str | None = None
    debit_msisdn: str | None = None
    merchant_invoice_number: str | None = None
    transaction_reference: str | None = None
    transaction_type: str | None = None
    message: dict[str, Any] = field(default_factory=dict, repr=False)
    raw: dict[str, Any] = field(default_factory=dict, repr=False)

    @property
    def is_subscription(self) -> bool:
        return self.type == "SubscriptionConfirmation"

    @property
    def is_payment(self) -> bool:
        return self.type == "Notification" and bool(self.trx_id)


def is_trusted_sns_url(url: str | None) -> bool:
    """True for https URLs on an Amazon SNS host. Check this before visiting SubscribeURL
    so a forged body cannot make your server fetch arbitrary URLs."""
    if not url:
        return False
    u = urlparse(url)
    return u.scheme == "https" and bool(_SNS_HOST.match(u.hostname or ""))


def parse_ipn(body: bytes | str | dict[str, Any]) -> IpnEvent:
    if isinstance(body, (bytes, str)):
        try:
            data = json.loads(body)
        except ValueError as exc:
            raise IpnError("IPN body is not JSON") from exc
    else:
        data = body
    if not isinstance(data, dict) or "Type" not in data:
        raise IpnError("IPN body has no SNS Type field")
    msg: Any = data.get("Message")
    if isinstance(msg, str):
        try:
            msg = json.loads(msg)
        except ValueError:
            msg = {"text": msg}
    if not isinstance(msg, dict):
        msg = {}
    return IpnEvent(
        type=str(data["Type"]),
        message_id=data.get("MessageId"),
        topic_arn=data.get("TopicArn"),
        subscribe_url=data.get("SubscribeURL"),
        trx_id=msg.get("trxID") or msg.get("trxId"),
        status=msg.get("transactionStatus"),
        amount=_dec(msg.get("amount")),
        currency=msg.get("currency"),
        debit_msisdn=msg.get("debitMSISDN"),
        merchant_invoice_number=msg.get("merchantInvoiceNumber"),
        transaction_reference=msg.get("transactionReference"),
        transaction_type=msg.get("transactionType"),
        message=msg,
        raw=data,
    )


def confirm_ipn(client: Any, event: IpnEvent) -> Transaction:
    """Look the notified transaction up with Search Transaction and check that it is
    completed and the amount matches. Returns the transaction or raises ``IpnError``."""
    if not event.trx_id:
        raise IpnError("notification has no trxID")
    trx: Transaction = client.search_transaction(event.trx_id)
    if not trx.completed:
        raise IpnError(f"transaction {event.trx_id} is {trx.transaction_status!r}")
    if event.amount is not None and trx.amount is not None and trx.amount != event.amount:
        raise IpnError(f"amount mismatch: IPN {event.amount}, bKash {trx.amount}")
    return trx
