# Changelog

All notable changes to this project are documented here. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses [Semantic Versioning](https://semver.org/).

## [Unreleased]

## [0.1.0] - 2026-12-07

### Added

- `BkashClient` for Tokenized Checkout V2: grant token, refresh token, create, execute and query payment, search transaction, refund and refund status
- Token caching with refresh at the 50-minute mark, a local guard for bKash's two-token-calls-per-hour limit and a file-backed token store for multi-process apps
- `execute_or_query` implementing bKash's timeout rule (query on timeout, `Completed` is success, `Initiated` means create again)
- Typed, frozen response dataclasses with `Decimal` amounts and the raw payload
- Error mapping for every documented payment and refund error code, with `retryable` and `customer_message`
- Framework-agnostic callback parser with signature check, `handle_callback` and an IPN (SNS) payload parser
- Request validation: amounts, BDT currency, `^[^<>&]*$` fields and length limits
- Sandbox and production base URLs, pluggable HTTP transport, `python -m bkash` sandbox smoke test
