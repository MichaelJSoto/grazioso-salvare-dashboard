## Problem

What is wrong or missing, and how do we know? Link the code review finding (D1 to D12) or issue.

## Decision

What this change does, and why this approach. Name at least one alternative and why it was not
chosen.

## Testing

- [ ] New or changed behavior has tests (a bug fix includes a test that failed before the fix)
- [ ] `ruff format .`, `ruff check .` and `python -m pytest` pass locally, with the MongoDB tests run, not skipped
- [ ] Output shown below where it helps a reviewer (for example an `explain()` summary or an error message)

## Security

What input does this change read or trust? Which database account runs it, and does that account
need any new role? Write "None" if the change touches no input, account, query or dependency.

- [ ] No password, connection string or other secret is in the diff (`tests/test_secrets.py` passes)
- [ ] New dependencies are pinned and pass `pip-audit --strict -r requirements.txt`

## Checklist

- [ ] Every new file has the header (programmer, date, version, intent, decision)
- [ ] README, CHANGELOG and configuration comments are updated if behavior changed
