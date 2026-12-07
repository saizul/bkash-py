# Security policy

Please report vulnerabilities privately through [GitHub private vulnerability reporting](https://github.com/saizul/bkash-py/security/advisories/new), not in public issues. You will get a reply within 5 working days.

Supported versions: the latest release.

This library handles payment credentials and tokens. In scope: anything that leaks `app_secret`, passwords or tokens (logs, exceptions, reprs, files with loose permissions), callback or IPN handling that could mark an unpaid order as paid, and request smuggling through unvalidated fields. Never include real credentials in a report.
