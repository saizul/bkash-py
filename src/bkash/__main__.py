"""Small command line for trying the sandbox: python -m bkash --help

Credentials come from BKASH_APP_KEY, BKASH_APP_SECRET, BKASH_USERNAME, BKASH_PASSWORD
(and BKASH_SANDBOX=false / BKASH_BASE_URL for production). Tokens are cached in
~/.cache/bkash-py/token.json so repeated runs do not hit the 2-per-hour grant limit.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from . import __version__
from .client import BkashClient
from .errors import BkashError
from .store import FileTokenStore


def _out(obj: Any) -> None:
    print(json.dumps(getattr(obj, "raw", obj), indent=2, default=str))


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(
        prog="python -m bkash",
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    p.add_argument("--version", action="version", version=f"bkash-py {__version__}")
    p.add_argument("--token-file", default=str(Path.home() / ".cache/bkash-py/token.json"))
    sub = p.add_subparsers(dest="cmd", required=True)
    c = sub.add_parser("create", help="create a payment and print the bKash URL")
    c.add_argument("--amount", required=True)
    c.add_argument("--invoice", required=True)
    c.add_argument("--callback", required=True)
    c.add_argument("--payer-reference")
    for name, arg, hlp in (
        ("execute", "payment_id", "execute a payment (with query fallback)"),
        ("query", "payment_id", "query a payment"),
        ("search", "trx_id", "search a transaction"),
    ):
        sp = sub.add_parser(name, help=hlp)
        sp.add_argument(arg)
    r = sub.add_parser("refund-status", help="list refunds of a transaction")
    r.add_argument("payment_id")
    r.add_argument("trx_id")
    args = p.parse_args(argv)
    try:
        client = BkashClient.from_env(token_store=FileTokenStore(args.token_file))
        if args.cmd == "create":
            res = client.create_payment(
                amount=args.amount,
                merchant_invoice_number=args.invoice,
                callback_url=args.callback,
                payer_reference=args.payer_reference,
            )
            _out(res)
            print(f"\nOpen this URL to pay: {res.bkash_url}", file=sys.stderr)
        elif args.cmd == "execute":
            _out(client.execute_or_query(args.payment_id))
        elif args.cmd == "query":
            _out(client.query_payment(args.payment_id))
        elif args.cmd == "search":
            _out(client.search_transaction(args.trx_id))
        else:
            _out(client.refund_status(payment_id=args.payment_id, trx_id=args.trx_id))
    except BkashError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


raise SystemExit(main())
