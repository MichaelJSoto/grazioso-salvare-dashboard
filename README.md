# Grazioso Salvare Dashboard

A secured, validated and indexed MongoDB back end for Grazioso Salvare's rescue dog search, rebuilt
from my CS 340 Client/Server Development Project Two for CS 499 Computer Science Capstone.

This README grows with each pull request. Version 2.0.0 replaces the CS 340 data layer's
hard-coded password, printed errors and hand-built connection string:

- Database logins come from environment variables in a git-ignored `.env` file (finding D8).
- The connection string percent-encodes the user name and password (finding D9).
- Failures raise named exceptions and are logged with secrets masked, so an outage is no longer
  reported as "no matching animals" (finding D5).
- The project runs its own MongoDB server with authentication on, and the tests run against it,
  locally and in CI (finding D12).

Version 2.1.0 gives each program an account that can do only its own job (finding D11):

| Account | Can | Cannot |
|---|---|---|
| `grazioso_dashboard` | read animals | change any record, read the audit log |
| `grazioso_writer` | read, add, change and remove animals; append to the audit log | read, edit or delete the audit log; change accounts, collections or indexes |
| `grazioso_owner` | manage accounts, collections and indexes; read the audit log | read or change any animal record |

Every create, update and delete is recorded in the insert-only `audit_log` collection with the
account, the time, the lookup and the record numbers. `tests/test_privileges.py` checks this table
against the server on every run.

See [CONTRIBUTING.md](CONTRIBUTING.md) to set it up and run the tests. The CS 340 files are in
[`original/`](original/), unchanged except for the redacted lab password.
