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

Version 2.2.0 closes the NoSQL injection path (finding D10) with two walls:

1. Every filter, projection, sort, change and new record passes through the allowlist in
   `grazioso/query.py`: known fields only, the comparison operators `$eq $ne $in $gt $gte $lt $lte`
   only, values of each field's type only, with sizes capped. `$where`, `$function`, `$expr`,
   `$regex` and `$or` are refused before anything is sent; `tests/test_query.py` holds 22 payloads.
2. The server runs with `javascriptEnabled: false`, so even a client that skips this package and
   logs in with a stolen dashboard password gets a refusal instead of running JavaScript.

Version 2.3.0 makes the database refuse bad data and duplicate record numbers:

- A `$jsonSchema` validator on `animals` (finding D7) requires every field except name and the
  two outcome fields, checks each type, allows only known animal types, sexes and outcomes, keeps
  ages from 0 to 1,560 weeks and coordinates on the globe, refuses any field not in the schema,
  and refuses an outcome dated before the animal's birth.
- `python -m grazioso.seed` imports the CSV with real numbers and dates and reports each refused
  row by line. The shelter file loads 9,999 of 10,000 rows; line 8056 (A749253) is refused
  because its outcome is dated seven weeks before its birth.
- New record numbers come from an atomic counter, backed by a unique index on `rec_num`
  (finding D6). Eight threads creating 120 records at once get 120 different numbers.

Version 2.4.0 makes the rescue queries indexed and moves the counting to the server (finding D3).
CS 340 matched breeds with an unanchored regular expression, which scans everything. Each record
now stores its breed parts (`breed_tokens`), so an exact `$in` finds the purebred, the mix and the
cross through the `rescue_filter` index, chosen with MongoDB's Equality, Sort, Range guideline.
The same animals come back for every profile (25, 19 and 32), and `explain()` shows the change:

| Profile | CS 340 regex | Now |
|---|---|---|
| Water Rescue | 9,999 documents examined | 25 documents, 29 index keys |
| Mountain or Wilderness Rescue | 9,999 documents examined | 19 documents, 26 index keys |
| Disaster or Individual Tracking | 9,999 documents examined | 32 documents, 39 index keys |

The indexes are not free: the full import takes about 720 ms with them against 430 ms without, and
they use about 460 KB, which is why there are three of them and not one per column. Breed and
outcome counts run as aggregation pipelines, so the unfiltered breed chart receives 548 bytes
instead of 3.99 MB of records. [`docs/evidence/README.md`](docs/evidence/README.md) has every
measurement and the command that reproduces it.

Version 2.5.0 replaces the Jupyter notebook with a standalone Dash app (findings D1 and D2):
`python -m grazioso.app`, then open http://127.0.0.1:8050. It reads through the read-only
dashboard account, pages, sorts and filters on the server (one page of ten rows per request),
says "no animals match" and "database unavailable" in words, and offers a capped CSV download
whose cells cannot run as spreadsheet formulas.

![The dashboard with Water Rescue selected](docs/screenshots/dashboard-water-rescue.png)

See [CONTRIBUTING.md](CONTRIBUTING.md) to set it up and run the tests. The CS 340 files are in
[`original/`](original/), unchanged except for the redacted lab password.
