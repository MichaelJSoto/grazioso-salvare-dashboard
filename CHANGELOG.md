# Changelog

Each version is one pull request. Finding IDs (D1 to D12) refer to my CS 499 code review of the
CS 340 project.

## 2.5.3 (comment review)

A review of every comment in `src/`, `scripts/` and `tests/`, for a reader new to MongoDB.

- Short inline comments on the lines a reader new to MongoDB would not follow: the custom roles
  and the owner's narrow roles, the allowlist query builder, the `$jsonSchema` validators, the
  atomic counter, the index keys and the aggregation stages, and the driver calls around them.
  File headers and docstrings are unchanged apart from their version lines.
- Step comments through the dashboard, so a reader can follow it without knowing Dash: each
  callback in `app/callbacks.py`, the chart and map in `app/figures.py`, the grid options in
  `app/layout.py`, the page, summary and export views in `app/views.py`, the server setup in
  `app/__init__.py`, and the command runner in `admin.py`. Every rule group in `style.css`, each
  CI job, `scripts/start_mongod.ps1`, the report writer in `scripts/evidence.py`, and the long
  test tables (injection payloads, hostile filter models, the CSV columns) have one too.
- `tests/test_secrets.py` no longer builds the old CS 340 lab password from two pieces in plain
  view. It keeps only the password's SHA-256 digest and flags any word in a scanned file that
  hashes to it. The planted-sample test uses a made-up value. 254 tests.

## 2.5.2 (security review)

A review of the finished enhancement, looking for problems it had added, found four:

- Names and breeds from the database were drawn by Plotly, which reads a few HTML tags, links
  included, in hover text and axis labels. They are now escaped.
- Some server errors reached the status line with MongoDB's own text. The exception message is
  now generic and the screen uses fixed wording; the details stay in the log (CWE-209).
- The dashboard answered requests for any host name, which DNS rebinding can exploit. Requests
  must now name 127.0.0.1, localhost or [::1], or a name in `GRAZIOSO_ALLOWED_HOSTS`.
- The README said the owner cannot read records. It holds no role that does, but its userAdmin
  role could grant itself one; the README now says so.

## 2.5.1 (documentation)

- README rewritten for two audiences: Grazioso Salvare staff (what the dashboard shows, how to use
  it, what each message means) and developers (setup, findings table, roles, security controls,
  measured results, limitations).
- This changelog, mapping every finding to its fix.
- Evidence rerun on this version.

## 2.5.0 (standalone dashboard): D1, D2

- `python -m grazioso.app` replaces the Jupyter notebook and the deprecated `jupyter_dash`.
- AG Grid in its infinite row model asks the server for ten rows at a time, with sorting and one
  filter per column. Dash 4 marks its DataTable for removal, so `dash-ag-grid` is used instead.
- `grazioso/filters.py` checks the grid's JSON filter model against the grid's columns, filter
  types and value types before the allowlist sees it.
- The status line tells results, no matches, a refused filter and an outage apart, names any
  column filters in words, and says how to get back from an empty result.
- The table and a selected-animal panel (details and map) sit side by side, so choosing a row
  visibly changes something; rows are identified by record number, so the choice follows that
  animal across pages and sorts. Clear filters appears while a column filter is set.
- The grid leads with the dog's own fields; Age sorts by weeks; pages hold 10, 25 or 50 rows
  and keep a full page's height; the line under the rescue types states each profile's sex,
  breeds and ages. The shelter's asterisked names and its Rto-Adopt outcome are explained where
  they appear, from the shelter's FAQ and the city's monthly reports.
- Breed and outcome panels come from the aggregation pipelines; the breed chart colors the
  selected animal's breed crimson and has a table version for screen readers.
- `assets/grid.js` names each filter button after its column and the checkbox column after its
  job, labels the table with its heading, stops filter boxes at the 50 characters the server
  accepts, and keeps headings over their columns when keyboard focus moves.
- CSV download, capped at 1,000 rows (stated beside the button), with formula-safe cells
  (CWE-1236).
- Security headers on every response; the referrer policy sends tile servers only the origin.

## 2.4.0 (indexes and aggregation): D3

- `breed_tokens` lets an exact `$in` find mixes and crosses; the queries return the same animals
  as the CS 340 regex (25, 19 and 32).
- Three indexes created in code: `rescue_filter` (Equality, Sort, Range order), `rec_num_unique`
  and `animal_id`.
- Breed and outcome counts run as aggregation pipelines.
- `scripts/evidence.py` measures before and after and records the CS 340 module's failures.

## 2.3.0 (schema validation and atomic record numbers): D6, D7

- `$jsonSchema` validator on `animals`, built from the field catalog, plus an `$expr` rule that an
  outcome cannot come before the birth date.
- `python -m grazioso.seed` imports the CSV with typed values and reports refused rows by line;
  the shelter file loads 9,999 rows and refuses line 8056.
- Record numbers from an atomic counter, backed by a unique index.
- `admin reset` lets the owner empty the data; the writer cannot.

## 2.2.0 (query allowlist): D10

- Every filter, projection, sort, change and new record passes through `grazioso/query.py`.
- `$where`, `$function`, `$expr`, `$regex` and `$or` are refused; text search is escaped by code.
- The server runs with `javascriptEnabled: false`.

## 2.1.0 (least privilege and audit log): D11

- Custom roles `shelterReader`, `shelterWriter` and `auditReader` replace the readWrite account.
- Insert-only `audit_log` with its own validator.
- Updates and deletes find their targets first and refuse to touch more than 1,000 records.

## 2.0.0 (secure connection): D4, D5, D8, D9, D12

- The `grazioso` package replaces `CRUD_Python_Module.py`.
- Logins from environment variables in a git-ignored `.env`; `quote_plus` connection strings.
- Named exceptions and masked logging replace printed errors.
- The project's own MongoDB 9.0.2 with logins required; `admin bootstrap` and `admin setup`.
- pytest against the real server, locally and in CI; header, docstring and secret-scan tests.
- Cleanups: the unused import, Python 2 class syntax and redundant string formatting (D4).

## 1.0 (CS 340 Project Two, August 2026)

The original CRUD module and Jupyter dashboard, kept in `original/`.
