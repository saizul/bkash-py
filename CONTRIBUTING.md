# Contributing to bkash-py

Thanks for helping out.

## Development setup

```bash
python -m venv .venv && . .venv/bin/activate
pip install -e ".[dev]"
ruff check . && ruff format --check . && mypy && pytest
```

All four must pass; CI runs the tests on Python 3.10, 3.11 and 3.13. Tests never touch the network.

## Tests

All HTTP goes through `bkash.transport`. Tests replace it with `tests/fake.py`, a scripted fake that records requests and returns canned bKash responses copied from the official documentation. Never put real merchant credentials, wallet numbers or tokens in tests or issues.

## API changes

When bKash changes an endpoint, link the page on https://developer.bka.sh/ in the PR description (append `.md` to a docs URL for the markdown version).

## Pull requests

- One change per PR, with a test.
- Update `CHANGELOG.md` under *Unreleased*.
- Keep the library dependency-free (standard library only).

## Good first issues

- Agreement (tokenized with agreement) endpoints: create/execute/cancel agreement, pay with agreement
- Auth & capture: capture and void
- Async client on top of `httpx` as an optional extra
- SNS signature verification for IPN as an optional extra
- Django and FastAPI example apps
