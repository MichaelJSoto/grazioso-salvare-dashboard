# Contributing to the Grazioso Salvare Dashboard

Thank you for helping. This guide covers how to set up the project, how a change moves from a
branch to `main`, and the standards every pull request is reviewed against.

## Set up

You need Python 3.12 and MongoDB Community Server 9.0 (only `mongod.exe` is used; mongosh is not
needed).

```
python -m venv .venv
.venv\Scripts\activate                 # Windows
source .venv/bin/activate              # macOS and Linux
python -m pip install -r requirements-dev.txt
python -m pip install -e . --no-deps
.\scripts\start_mongod.ps1             # starts the project's own server on 127.0.0.1:27018
python -m grazioso.admin bootstrap     # once: creates the owner account, saves it to .env
python -m grazioso.admin setup         # creates the application accounts, saves them to .env
python -m grazioso.seed                # imports the shelter data as the writer account
python -m grazioso.app                 # the dashboard on http://127.0.0.1:8050
python -m pytest
```

`python scripts/evidence.py` remeasures everything in `docs/evidence/` (about four minutes; it
uses the scratch test database, so do not run it while the tests run).

`.env` holds every database password. It is ignored by Git and must never be committed or pasted
into an issue. Run `python -m grazioso.admin setup` again to rotate the application passwords.

Without a running server the MongoDB tests are skipped and say why. CI sets
`GRAZIOSO_REQUIRE_MONGO=1`, which turns that skip into a failure, so a pull request cannot pass
CI without running them.

## How a change reaches `main`

1. Branch from `main` with a short, descriptive name: `feature/<topic>` or `fix/<topic>`.
2. Keep each branch to one idea. A reviewer should be able to read the whole diff in one sitting
   (a few hundred lines is a good limit).
3. Before you push, run the same checks CI runs:

   ```
   ruff format .
   ruff check .
   python -m pytest
   pip-audit --strict -r requirements.txt
   ```

4. Open a pull request. The template asks for the problem, the decision you made and the
   alternatives you rejected, how you tested it, and what it changes for security. That write-up
   is the record future maintainers will read, so give the reasons, not just the result.
5. CI must pass, and one review must approve, before the branch is merged.

## Code standards

**Every file starts with a header** that names the programmer, date and version, and states the
file's intent and the main decision behind it. Python files use the module docstring:

```python
"""One line on what this module is for.

Programmer: Your Name
Date: Month Day, Year
Version: 2.0.0
Course: (if it applies)

Intent:
    What problem this file solves, in two or three sentences.

Decision:
    The design choice a reader would otherwise question, and why it was made.
"""
```

TOML, YAML, configuration, PowerShell and requirements files use the same fields in `#` comments.

**Comments explain intent and decisions**, not what a line plainly does. "The default is one
record, so a broad lookup cannot change thousands" is useful; "update the record" is not.

**Every module, class, function, method and test has a docstring**, private helpers and nested
functions included. Say what it does and why, with its cost where that matters. For a test, say
what it proves and the code review finding (D1 to D12) or claim it backs. Ruff's D1 rules fail CI
on a public definition without one, and `test_every_definition_has_a_docstring` in
`tests/test_headers.py` fails on the private and nested ones that D1 skips.

**Tests run against a real MongoDB server.** Use the fixtures in `tests/conftest.py`, which
provision a scratch database with the same `admin.provision()` the real setup uses and remove it
afterward. Do not replace the driver with a fake: the CS 340 harness did, and logins, roles and
real driver errors went untested (finding D12).

**Errors are for people.** Raise `ConfigError`, `InvalidRequestError`, `DataAccessError` or one of
their subclasses with one sentence that says what was wrong and how to fix it. Never print an
error and return an empty value: that is how an outage looked like "no matches" in CS 340.

## Security checklist for reviewers

- No password, user name or connection string is written in code, tests or documentation. Settings
  come from the environment through `grazioso.config.load_settings()`.
- Every connection string is built by `grazioso.config.build_uri()`, which percent-encodes the
  user name and password.
- Text from the database is never placed into HTML or into Plotly labels without escaping, and an
  error shown to a person is fixed wording, never the server's own message.
- The dashboard answers only the host names in `grazioso.app.allowed_hosts()`.
- Log messages never include a password or a full URI. `grazioso.logs.RedactSecrets` masks them as
  a second line of defense, not as permission to log them.
- A new or upgraded dependency is pinned to an exact version in `requirements.txt` and must pass
  `pip-audit --strict`.

## Reviewing

Review the change, not the person. Be specific ("line 42 reads the password before checking the
role"), say whether a comment blocks the merge or is a suggestion, and approve once the blocking
points are fixed. Authors: reply to every comment, even if only to say it is done.
