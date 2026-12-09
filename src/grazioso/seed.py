"""Imports the Austin Animal Center CSV into MongoDB and reports every refused row by line number.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.5.3
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Replace the CS 340 mongoimport step with a Python import that types every value (numbers as
    numbers, dates as dates), derives the indexed breed parts, and tells staff exactly which rows
    were refused and why, instead of loading whatever the file holds. "No dirty data in" is the
    rule CS 340 stated but never enforced (finding D7).

Decision:
    Two passes with one authority. Python converts each row and reports anything that cannot even
    be converted (a word where a number belongs). Every semantic rule (ranges, allowed values,
    birth before outcome) is left to the server's validator, so there is one place the rules
    live and the import cannot disagree with it. insert_many runs unordered, so every good row is
    saved even when some fail, and each failure the server reports by position is mapped back to
    its CSV line. The import runs as the writer account and refuses a collection that already has
    records; emptying it is the owner's `admin reset`, so a mistaken import cannot wipe the data.

Usage:
    python -m grazioso.seed                          # imports data/aac_shelter_outcomes.csv
    python -m grazioso.seed path/to/file.csv --report rejects.json
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import sys
from dataclasses import asdict, dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from pymongo.database import Database
from pymongo.errors import BulkWriteError, PyMongoError

from grazioso import audit, counters
from grazioso.config import connect, load_env_file, load_settings
from grazioso.errors import GraziosoError
from grazioso.fields import breed_tokens
from grazioso.logs import configure_logging
from grazioso.schema import explain_rejection

LOG = logging.getLogger(__name__)

DEFAULT_CSV = Path(__file__).resolve().parents[2] / "data" / "aac_shelter_outcomes.csv"
# The file is untrusted input: refuse anything far larger than the 2 MB shelter export.
MAX_BYTES = 50 * 1024 * 1024
MAX_ROWS = 200_000
TEXT = ("animal_id", "animal_type", "breed", "color", "sex_upon_outcome", "age_upon_outcome")
OPTIONAL_TEXT = ("name", "outcome_type", "outcome_subtype")
NUMBERS = ("age_upon_outcome_in_weeks", "location_lat", "location_long")
REQUIRED_COLUMNS = {"", *TEXT, *OPTIONAL_TEXT, *NUMBERS, "date_of_birth", "datetime"}


class RowError(ValueError):
    """A CSV row that cannot be converted to a record; the message says which value and why."""


@dataclass
class Rejected:
    """One refused row: its line in the file, its animal ID, and the reason."""

    line: int
    animal_id: str
    reason: str


@dataclass
class SeedReport:
    """What an import did: rows read, records inserted, and every rejected row."""

    rows_read: int = 0
    inserted: int = 0
    rejected: list[Rejected] = field(default_factory=list)


def _date(value: str, column: str) -> datetime:
    """Parses "2017-04-11" or "2017-04-11 09:00:00" (or the T form) into a datetime."""
    text = value.strip().replace("T", " ")
    for pattern in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(text, pattern)
        except ValueError:
            continue
    raise RowError(f"{column} {value!r} is not a date")


def _number(value: str, column: str) -> float:
    """Parses a decimal number, refusing text, NaN and infinity."""
    try:
        number = float(value)
    except ValueError:
        raise RowError(f"{column} {value!r} is not a number") from None
    if number != number or number in (float("inf"), float("-inf")):
        raise RowError(f"{column} is not a finite number")
    return number


def parse_row(row: dict[str, str]) -> dict[str, Any]:
    """Converts one CSV row into a typed record, or raises RowError naming the bad value.

    The unnamed first column becomes rec_num. Empty optional text (an animal with no name) is
    left out instead of being stored as "", so "has no name" is one state, not two. The CS 340
    monthyear column is dropped; it repeats datetime as text.
    """
    rec_num = row.get("", "").strip()
    if not rec_num.isdigit():
        raise RowError(f"the record number {rec_num!r} is not a whole number")
    record: dict[str, Any] = {"rec_num": int(rec_num)}
    for column in TEXT:
        record[column] = row[column].strip()
    for column in OPTIONAL_TEXT:
        if row[column].strip():
            record[column] = row[column].strip()
    for column in NUMBERS:
        record[column] = _number(row[column], column)
    record["date_of_birth"] = _date(row["date_of_birth"], "date_of_birth")
    record["datetime"] = _date(row["datetime"], "datetime")
    record["breed_tokens"] = breed_tokens(record["breed"]) or [record["breed"]]
    return record


def load_rows(path: Path) -> tuple[list[tuple[int, dict[str, Any]]], SeedReport]:
    """Reads and converts the file, returning (line, record) pairs and a report of conversion failures.

    csv.DictReader handles quoted fields; reader.line_num gives the file line of each row, which
    is what staff need to find it in a spreadsheet. Cost is O(n) in the number of rows.
    """
    if path.stat().st_size > MAX_BYTES:
        raise GraziosoError(
            f"{path.name} is larger than {MAX_BYTES // (1024 * 1024)} MB; refusing to import it."
        )
    report = SeedReport()
    records: list[tuple[int, dict[str, Any]]] = []
    with path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        missing = REQUIRED_COLUMNS - set(reader.fieldnames or [])
        if missing:
            raise GraziosoError(f"{path.name} is missing the column(s) {sorted(missing)}.")
        for row in reader:
            report.rows_read += 1
            if report.rows_read > MAX_ROWS:
                raise GraziosoError(f"{path.name} has more than {MAX_ROWS:,} rows; refusing to import it.")
            try:
                records.append((reader.line_num, parse_row(row)))
            except RowError as exc:
                report.rejected.append(Rejected(reader.line_num, row.get("animal_id", ""), str(exc)))
    return records, report


def seed(database: Database, path: Path, actor: str) -> SeedReport:
    """Imports `path` into an empty animals collection and returns the report.

    Raises:
        GraziosoError: The collection already holds records, or the file is unusable.
        PyMongoError: The server failed for a reason other than refusing individual rows.
    """
    # Reads the count the server keeps for the collection instead of scanning every record.
    existing = database["animals"].estimated_document_count()
    if existing:
        raise GraziosoError(
            f"animals already holds {existing:,} records. Run `python -m grazioso.admin reset` first."
        )
    records, report = load_rows(path)
    documents = [record for _, record in records]
    failed: set[int] = set()
    if documents:
        try:
            # ordered=False keeps inserting after a refused record instead of stopping at it.
            result = database["animals"].insert_many(documents, ordered=False)
            report.inserted = len(result.inserted_ids)
        except BulkWriteError as exc:
            report.inserted = exc.details.get("nInserted", 0)
            # Each write error names the position of the refused record in the list sent.
            for error in exc.details.get("writeErrors", []):
                line, record = records[error["index"]]
                failed.add(error["index"])
                # 11000 is MongoDB's duplicate key error, raised here by the unique rec_num index.
                if error.get("code") == 11000:
                    reason = f"record number {record['rec_num']} appears twice"
                else:
                    reason = explain_rejection(error.get("errInfo"))
                report.rejected.append(
                    Rejected(line, record.get("animal_id", ""), f"refused by the database: {reason}")
                )
    report.rejected.sort(key=lambda item: item.line)
    saved = [record["rec_num"] for index, record in enumerate(documents) if index not in failed]
    if saved:
        # The file brings its own record numbers, so the counter must continue after the highest.
        counters.raise_floor(database, max(saved))
        audit.record(
            database,
            actor=actor,
            action="create",
            target="animals",
            count=report.inserted,
            ids=saved,
            lookup={"import": path.name},
        )
    return report


def main(argv: list[str] | None = None) -> int:
    """Runs the import as the writer account and prints the report; returns the exit code."""
    parser = argparse.ArgumentParser(prog="python -m grazioso.seed", description=__doc__.splitlines()[0])
    parser.add_argument("csv", nargs="?", type=Path, default=DEFAULT_CSV)
    parser.add_argument("--report", type=Path, help="also write the rejected rows to this JSON file")
    args = parser.parse_args(argv)
    configure_logging()
    load_env_file()
    try:
        settings = load_settings("writer")
        with connect(settings) as client:
            report = seed(client[settings.database], args.csv, settings.username)
    except (GraziosoError, PyMongoError, OSError) as exc:
        LOG.error("import failed: %s", exc)
        return 1
    print(f"Read {report.rows_read:,} rows; inserted {report.inserted:,}; rejected {len(report.rejected):,}.")
    for item in report.rejected:
        print(f"  line {item.line} ({item.animal_id}): {item.reason}")
    if args.report:
        args.report.write_text(json.dumps(asdict(report), indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
