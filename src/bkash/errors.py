"""Exceptions and the bKash error code table.

Codes and descriptions are from the bKash developer documentation
(https://developer.bka.sh/docs/payment-error-codes and /docs/refund-error-codes).
"""

from __future__ import annotations

from typing import Any

PAYMENT_ERROR_CODES: dict[str, str] = {
    "2001": "Invalid App Key",
    "2002": "Invalid Payment ID",
    "2003": "Process failed",
    "2004": "Invalid firstPaymentDate",
    "2005": "Invalid frequency",
    "2006": "Invalid amount",
    "2007": "Invalid currency",
    "2008": "Invalid intent",
    "2009": "Invalid Wallet",
    "2010": "Invalid OTP",
    "2011": "Invalid PIN",
    "2012": "Invalid Receiver MSISDN",
    "2013": "Resend Limit Exceeded",
    "2014": "Wrong PIN",
    "2015": "Wrong PIN count exceeded",
    "2016": "Wrong verification code",
    "2017": "Wrong verification limit exceeded",
    "2018": "OTP verification time expired",
    "2019": "PIN verification time expired",
    "2020": "Exception Occurred",
    "2021": "Invalid Mandate ID",
    "2022": "The mandate does not exist",
    "2023": "Insufficient Balance",
    "2024": "Exception occurred",
    "2025": "Invalid request body",
    "2026": "The reversal amount cannot be greater than the original transaction amount",
    "2027": "The mandate corresponding to the payer reference number already exists",
    "2028": "Reverse failed because the transaction serial number does not exist",
    "2029": "Duplicate for all transactions",
    "2030": "Invalid mandate request type",
    "2031": "Invalid merchant invoice number",
    "2032": "Invalid transfer type",
    "2033": "Transaction not found",
    "2034": "The original transaction has already been reversed",
    "2035": "The initiator has no permission to reverse the transaction",
    "2036": "The direct debit mandate is not in Active state",
    "2037": "The debit party account state prohibits this transaction",
    "2038": "Debit party identity tag prohibits this transaction",
    "2039": "The credit party account state prohibits this transaction",
    "2040": "Credit party identity tag prohibits this transaction",
    "2041": "Credit party identity does not support the current service",
    "2042": "The initiator has no permission to reverse the transaction",
    "2043": "The security credential of the subscriber is incorrect",
    "2044": "Identity has not subscribed to the expected service or is not active",
    "2045": "The MSISDN of the customer does not exist",
    "2046": "Identity has not subscribed to a product that contains requested service",
    "2047": "TLV Data Format Error",
    "2048": "Invalid Payer Reference",
    "2049": "Invalid Merchant Callback URL",
    "2050": "Agreement already exists between payer and merchant",
    "2051": "Invalid Agreement ID",
    "2052": "Agreement is in incomplete state",
    "2053": "Agreement has already been cancelled",
    "2054": "Agreement execution pre-requisite hasn't been met",
    "2055": "Invalid Agreement State",
    "2056": "Invalid Payment State",
    "2057": "Not a bKash Account",
    "2058": "Not a Customer Wallet",
    "2059": "Multiple OTP request for a single session denied",
    "2060": "Payment execution pre-requisite hasn't been met",
    "2061": "Only the agreement or payment initiator can perform this action",
    "2062": "The payment has already been completed",
    "2063": "Mode is not valid as per request data",
    "2064": "This product mode currently unavailable",
    "2065": "Mandatory field missing",
    "2066": "Agreement is not shared with other merchant",
    "2067": "Invalid permission",
    "2068": "Transaction has already been completed",
    "2069": "Transaction has already been cancelled",
    "2116": "The agreement execution has already been completed",
    "2117": "The payment execution has already been completed",
    "2118": "The Platform value is invalid",
    "2119": "The authorized payment has already been processed",
    "503": "System is undergoing maintenance. Please try again later",
}

REFUND_ERROR_CODES: dict[str, str] = {
    "2071": "Refund not allowed after the refund window",
    "2072": "Refund amount not valid",
    "2073": "Invalid SKU",
    "2074": "The transaction cannot be reversed",
    "2075": "SKU Character Limit Exceeded",
    "2076": "Reason Character Limit Exceeded",
    "2077": "Invalid TrxID",
    "2078": "Invalid Reason",
    "2079": "Invalid app Token",
    "2080": "The identity is not permitted to initiate this transaction",
    "2081": "The debit or credit party state prohibits this transaction",
    "2082": "The merchant is not permitted to initiate this transaction",
    "2127": "Transaction not yet completed",
}

ERROR_CODES: dict[str, str] = {**PAYMENT_ERROR_CODES, **REFUND_ERROR_CODES}

# Errors the customer caused on the bKash page; show the message and let them try again.
CUSTOMER_CODES = frozenset(
    {"2009", "2010", "2011", "2013", "2014", "2015", "2016", "2017", "2018", "2019", "2023"}
    | {"2057", "2058", "2059"}
)
# Configuration or credential problems on the merchant side.
AUTH_CODES = frozenset({"2001", "2043", "2079", "9999"})
# Temporary conditions: retrying later can succeed.
RETRYABLE_CODES = frozenset({"503", "2003", "2020", "2024"})
# The operation already happened: treat as success after confirming with query/search.
ALREADY_DONE_CODES = frozenset({"2062", "2068", "2116", "2117"})


class BkashError(Exception):
    """Base error. ``code`` is bKash's ``externalCode``/``statusCode`` when there is one."""

    def __init__(
        self,
        message: str,
        *,
        code: str | None = None,
        internal_code: str | None = None,
        http_status: int | None = None,
        raw: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(f"[{code}] {message}" if code else message)
        self.message = message
        self.code = code
        self.internal_code = internal_code
        self.http_status = http_status
        self.raw = raw or {}

    @property
    def description(self) -> str | None:
        """The documented meaning of ``code``, if known."""
        return ERROR_CODES.get(self.code or "")

    @property
    def retryable(self) -> bool:
        return self.code in RETRYABLE_CODES

    @property
    def already_done(self) -> bool:
        """True when bKash says the payment/agreement was already completed."""
        return self.code in ALREADY_DONE_CODES

    @property
    def customer_message(self) -> str:
        """Text that is safe to show the customer (bKash asks merchants to show the message,
        not the code)."""
        return self.message or self.description or "Payment could not be completed."


class BkashAPIError(BkashError):
    """bKash answered with an error payload."""


class BkashAuthError(BkashAPIError):
    """Wrong credentials, app key or token."""


class BkashCustomerError(BkashAPIError):
    """The customer entered a wrong PIN/OTP, has insufficient balance and similar."""


class BkashRateLimitError(BkashError):
    """Raised locally before calling Grant/Refresh Token more than twice in an hour, which
    would get the app blocked by bKash for an hour."""


class BkashTimeout(BkashError):
    """No response within the timeout. The operation may still have succeeded."""


class BkashTransportError(BkashError):
    """Network failure or an unreadable response."""


class BkashValidationError(BkashError, ValueError):
    """A request value was rejected locally before sending it."""


def error_from_payload(payload: dict[str, Any], http_status: int | None = None) -> BkashAPIError:
    code = payload.get("externalCode") or payload.get("statusCode") or payload.get("errorCode")
    code = str(code) if code is not None else None
    message = (
        payload.get("errorMessageEn")
        or payload.get("statusMessage")
        or payload.get("errorMessage")
        or payload.get("message")
        or ERROR_CODES.get(code or "")
        or "Unknown bKash error"
    )
    message = str(message).strip()
    internal = payload.get("internalCode")
    cls: type[BkashAPIError] = BkashAPIError
    if code in AUTH_CODES or http_status in (401, 403):
        cls = BkashAuthError
    elif code in CUSTOMER_CODES:
        cls = BkashCustomerError
    return cls(
        message,
        code=code,
        internal_code=str(internal) if internal else None,
        http_status=http_status,
        raw=payload,
    )
