"""Typed views of bKash responses. Every model keeps the full payload in ``raw``."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

COMPLETED = "Completed"
INITIATED = "Initiated"

# bKash: refresh "ideally between the 50th and 55th minute" of a 60-minute token.
REFRESH_MARGIN = 600
REFRESH_TOKEN_LIFETIME = 30 * 24 * 3600


def _dec(v: Any) -> Decimal | None:
    if v is None or v == "":
        return None
    try:
        return Decimal(str(v))
    except InvalidOperation:
        return None


def _s(d: dict[str, Any], *keys: str) -> str | None:
    """First non-empty value among ``keys`` (V2 uses paymentId, older APIs paymentID)."""
    for k in keys:
        v = d.get(k)
        if v not in (None, ""):
            return str(v)
    return None


@dataclass(frozen=True)
class Token:
    id_token: str = field(repr=False)
    refresh_token: str = field(repr=False)
    expires_at: float
    refresh_expires_at: float
    token_type: str = "Bearer"  # noqa: S105

    @classmethod
    def from_response(cls, d: dict[str, Any], now: float | None = None) -> Token:
        now = time.time() if now is None else now
        try:
            ttl = int(d.get("expires_in") or 3600)
        except (TypeError, ValueError):
            ttl = 3600
        return cls(
            id_token=str(d["id_token"]),
            refresh_token=str(d.get("refresh_token") or ""),
            expires_at=now + ttl,
            refresh_expires_at=now + REFRESH_TOKEN_LIFETIME,
            token_type=str(d.get("token_type") or "Bearer"),
        )

    def is_valid(self, now: float) -> bool:
        return now < self.expires_at - 30

    def needs_refresh(self, now: float) -> bool:
        return now >= self.expires_at - REFRESH_MARGIN

    def can_refresh(self, now: float) -> bool:
        return bool(self.refresh_token) and now < self.refresh_expires_at - 60

    def to_dict(self) -> dict[str, Any]:
        return {
            "id_token": self.id_token,
            "refresh_token": self.refresh_token,
            "expires_at": self.expires_at,
            "refresh_expires_at": self.refresh_expires_at,
            "token_type": self.token_type,
        }

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Token:
        return cls(
            id_token=str(d["id_token"]),
            refresh_token=str(d.get("refresh_token") or ""),
            expires_at=float(d["expires_at"]),
            refresh_expires_at=float(d.get("refresh_expires_at") or 0),
            token_type=str(d.get("token_type") or "Bearer"),
        )


@dataclass(frozen=True)
class CreatedPayment:
    """Response of Create Payment. Redirect the customer to ``bkash_url``."""

    payment_id: str
    bkash_url: str
    amount: Decimal | None
    currency: str | None
    intent: str | None
    merchant_invoice_number: str | None
    transaction_status: str | None
    create_time: str | None
    callback_url: str | None
    success_callback_url: str | None
    failure_callback_url: str | None
    cancelled_callback_url: str | None
    signature: str | None
    raw: dict[str, Any] = field(repr=False, compare=False)

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> CreatedPayment:
        return cls(
            payment_id=_s(d, "paymentId", "paymentID") or "",
            bkash_url=_s(d, "bkashURL", "bKashURL") or "",
            amount=_dec(d.get("amount")),
            currency=_s(d, "currency"),
            intent=_s(d, "intent"),
            merchant_invoice_number=_s(d, "merchantInvoiceNumber"),
            transaction_status=_s(d, "transactionStatus"),
            create_time=_s(d, "paymentCreateTime"),
            callback_url=_s(d, "callbackURL"),
            success_callback_url=_s(d, "successCallbackURL"),
            failure_callback_url=_s(d, "failureCallbackURL"),
            cancelled_callback_url=_s(d, "cancelledCallbackURL"),
            signature=_s(d, "signature"),
            raw=d,
        )


@dataclass(frozen=True)
class PaymentStatus:
    """Response of Execute Payment or Query Payment."""

    payment_id: str
    transaction_status: str | None
    trx_id: str | None
    amount: Decimal | None
    currency: str | None
    intent: str | None
    merchant_invoice_number: str | None
    payer_reference: str | None
    payer_account: str | None
    payer_type: str | None
    verification_status: str | None
    execute_time: str | None
    credited_amount: Decimal | None
    coupon_amount: Decimal | None
    max_refundable_amount: Decimal | None
    service_fee: Decimal | None
    raw: dict[str, Any] = field(repr=False, compare=False)

    @property
    def completed(self) -> bool:
        return self.transaction_status == COMPLETED and bool(self.trx_id)

    @property
    def initiated(self) -> bool:
        return self.transaction_status == INITIATED

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> PaymentStatus:
        return cls(
            payment_id=_s(d, "paymentId", "paymentID") or "",
            transaction_status=_s(d, "transactionStatus"),
            trx_id=_s(d, "trxId", "trxID"),
            amount=_dec(d.get("amount")),
            currency=_s(d, "currency"),
            intent=_s(d, "intent"),
            merchant_invoice_number=_s(d, "merchantInvoiceNumber", "merchantInvoice"),
            payer_reference=_s(d, "payerReference"),
            payer_account=_s(d, "payerAccount", "customerMsisdn"),
            payer_type=_s(d, "payerType"),
            verification_status=_s(d, "verificationStatus"),
            execute_time=_s(d, "paymentExecuteTime"),
            credited_amount=_dec(d.get("creditedAmount")),
            coupon_amount=_dec(d.get("couponAmount")),
            max_refundable_amount=_dec(d.get("maxRefundableAmount")),
            service_fee=_dec(d.get("serviceFee")),
            raw=d,
        )


@dataclass(frozen=True)
class Transaction:
    """Response of Search Transaction."""

    trx_id: str
    transaction_status: str | None
    transaction_type: str | None
    amount: Decimal | None
    currency: str | None
    payer_account: str | None
    payer_type: str | None
    organization_account: str | None
    initiation_time: str | None
    completed_time: str | None
    service_fee: Decimal | None
    credited_amount: Decimal | None
    coupon_amount: Decimal | None
    max_refundable_amount: Decimal | None
    raw: dict[str, Any] = field(repr=False, compare=False)

    @property
    def completed(self) -> bool:
        return self.transaction_status == COMPLETED

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Transaction:
        return cls(
            trx_id=_s(d, "trxId", "trxID") or "",
            transaction_status=_s(d, "transactionStatus"),
            transaction_type=_s(d, "transactionType"),
            amount=_dec(d.get("amount")),
            currency=_s(d, "currency"),
            payer_account=_s(d, "payerAccount", "customerMsisdn"),
            payer_type=_s(d, "payerType"),
            organization_account=_s(d, "organizationAccount", "organizationShortCode"),
            initiation_time=_s(d, "initiationTime"),
            completed_time=_s(d, "completedTime"),
            service_fee=_dec(d.get("serviceFee")),
            credited_amount=_dec(d.get("creditedAmount")),
            coupon_amount=_dec(d.get("couponAmount")),
            max_refundable_amount=_dec(d.get("maxRefundableAmount")),
            raw=d,
        )


@dataclass(frozen=True)
class Refund:
    """One refund: the Refund response, or an entry of Refund Status."""

    refund_trx_id: str
    status: str | None
    amount: Decimal | None
    completed_time: str | None
    original_trx_id: str | None = None
    original_trx_amount: Decimal | None = None
    currency: str | None = None
    sku: str | None = None
    reason: str | None = None
    raw: dict[str, Any] = field(default_factory=dict, repr=False, compare=False)

    @property
    def completed(self) -> bool:
        return self.status == COMPLETED

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> Refund:
        return cls(
            refund_trx_id=_s(d, "refundTrxId", "refundTrxID") or "",
            status=_s(d, "refundTransactionStatus", "transactionStatus"),
            amount=_dec(d.get("refundAmount", d.get("amount"))),
            completed_time=_s(d, "completedTime"),
            original_trx_id=_s(d, "originalTrxId", "originalTrxID"),
            original_trx_amount=_dec(d.get("originalTrxAmount")),
            currency=_s(d, "currency"),
            sku=_s(d, "sku"),
            reason=_s(d, "reason"),
            raw=d,
        )


@dataclass(frozen=True)
class RefundStatus:
    """Response of Refund Status: every refund made against one transaction."""

    original_trx_id: str
    original_trx_amount: Decimal | None
    original_trx_completed_time: str | None
    refunds: tuple[Refund, ...]
    raw: dict[str, Any] = field(repr=False, compare=False)

    @property
    def refunded_total(self) -> Decimal:
        return sum((r.amount or Decimal(0) for r in self.refunds if r.completed), Decimal(0))

    @classmethod
    def from_dict(cls, d: dict[str, Any]) -> RefundStatus:
        items = d.get("refundTransactions")
        if not isinstance(items, list):
            # single-refund shape (older API)
            items = [d] if d.get("refundTrxId") or d.get("refundTrxID") else []
        return cls(
            original_trx_id=_s(d, "originalTrxId", "originalTrxID") or "",
            original_trx_amount=_dec(d.get("originalTrxAmount")),
            original_trx_completed_time=_s(d, "originalTrxCompletedTime"),
            refunds=tuple(Refund.from_dict(x) for x in items if isinstance(x, dict)),
            raw=d,
        )
