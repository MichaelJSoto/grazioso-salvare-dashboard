"""The candidate shortlist download: the current view as CSV, safe to open in a spreadsheet.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.5.0
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Let shelter staff take the candidates on screen to a meeting or to a trainer, which in CS 340
    meant copying rows out of the table by hand.

Decision:
    A spreadsheet treats a cell that starts with =, +, -, @, a tab or a carriage return as a
    formula, so a name typed into the shelter's records as =HYPERLINK(...) would run when staff
    opened the file (CSV injection, CWE-1236). Following OWASP's guidance, any text cell that
    starts with one of those characters is prefixed with a single quote, which makes the
    spreadsheet show it as text. Numbers and dates are written as values and are never prefixed.
    The export reads through the dashboard's read-only account and is capped at MAX_ROWS, so a
    download can never pull the whole collection.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable
from datetime import datetime
from typing import Any

MAX_ROWS = 1000
FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def neutralize(value: Any) -> Any:
    """Returns text that cannot start a spreadsheet formula; other values pass through."""
    if isinstance(value, str) and value.startswith(FORMULA_START):
        return "'" + value
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M")
    return value


def to_csv(records: Iterable[dict[str, Any]], columns: list[str], headings: list[str]) -> str:
    """Writes `records` as CSV with one row per record, the given columns in order, and safe cells."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\r\n")
    writer.writerow(headings)
    for record in records:
        writer.writerow([neutralize(record.get(column, "")) for column in columns])
    return buffer.getvalue()
