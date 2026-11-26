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

See [CONTRIBUTING.md](CONTRIBUTING.md) to set it up and run the tests. The CS 340 files are in
[`original/`](original/), unchanged except for the redacted lab password.
