"""Tests for the CSV import: typed records, breed parts, and every refused row reported by line (D7).

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.5.3
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Prove that the import converts every value to its real type, refuses rows it cannot convert,
    lets the server's validator refuse rows that break a rule, and names each refused row by its
    line in the file. The real shelter file must load with exactly one refusal: line 8056, an
    outcome recorded seven weeks before the animal's birth.

Decision:
    Small files written to a temporary folder test each path quickly; one test imports the full
    10,000-row file into the scratch database, because the claim in the README and the narrative
    is about that file, so the file itself is tested.
"""

from __future__ import annotations

import csv
from pathlib import Path

import pytest

from grazioso import counters
from grazioso.errors import GraziosoError
from grazioso.seed import DEFAULT_CSV, RowError, load_rows, parse_row, seed

# The 16 columns of the shelter's CSV export, in order; the first, unnamed one is the row number.
HEADER = [
    "",
    "age_upon_outcome",
    "animal_id",
    "animal_type",
    "breed",
    "color",
    "date_of_birth",
    "datetime",
    "monthyear",
    "name",
    "outcome_subtype",
    "outcome_type",
    "sex_upon_outcome",
    "location_lat",
    "location_long",
    "age_upon_outcome_in_weeks",
]
# One valid row, matching HEADER column by column; each test changes only what it is testing.
GOOD = [
    "1",
    "1 year",
    "A750806",
    "Dog",
    "German Shepherd Mix",
    "Black",
    "2016-05-31",
    "2017-09-26 14:46:00",
    "2017-09-26T14:46:00",
    "Precious",
    "",
    "Return to Owner",
    "Intact Female",
    "30.75",
    "-97.48",
    "69.1",
]


def row(**changes: str) -> list[str]:
    """Returns GOOD with some columns changed, by column name."""
    values = dict(zip(HEADER, GOOD, strict=True))
    values.update(changes)
    return [values[column] for column in HEADER]


def write_csv(folder: Path, rows: list[list[str]]) -> Path:
    """Writes a CSV with the shelter's header and `rows`, and returns its path."""
    path = folder / "animals.csv"
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(HEADER)
        writer.writerows(rows)
    return path


def test_row_is_converted_to_typed_values():
    """Numbers become floats, dates become datetimes, an empty subtype is left out, monthyear is dropped."""
    record = parse_row(dict(zip(HEADER, GOOD, strict=True)))
    assert record["rec_num"] == 1
    assert record["age_upon_outcome_in_weeks"] == 69.1
    assert record["datetime"].isoformat() == "2017-09-26T14:46:00"
    assert record["breed_tokens"] == ["German Shepherd"]
    assert "outcome_subtype" not in record
    assert "monthyear" not in record


@pytest.mark.parametrize(
    ("changes", "message"),
    [
        ({"location_lat": "north"}, "location_lat 'north' is not a number"),
        ({"age_upon_outcome_in_weeks": "nan"}, "not a finite number"),
        ({"date_of_birth": "31/05/2016"}, "date_of_birth '31/05/2016' is not a date"),
        ({"": "x1"}, "record number 'x1' is not a whole number"),
    ],
)
def test_unconvertible_values_are_named(changes, message):
    """A value that cannot be converted raises RowError naming the column and the value."""
    with pytest.raises(RowError, match=message):
        parse_row(dict(zip(HEADER, row(**changes), strict=True)))


def test_conversion_failures_are_reported_by_line(tmp_path):
    """The report gives the file line of each unconvertible row, counting the header as line 1."""
    path = write_csv(tmp_path, [row(), row(**{"": "2", "location_long": "west"}), row(**{"": "3"})])
    records, report = load_rows(path)
    assert [line for line, _ in records] == [2, 4]
    assert report.rows_read == 3
    assert [(item.line, item.reason) for item in report.rejected] == [
        (3, "location_long 'west' is not a number")
    ]


def test_missing_columns_are_refused(tmp_path):
    """A file without the expected columns is refused before any row is read."""
    path = tmp_path / "wrong.csv"
    path.write_text("animal_id,breed\nA1,Beagle\n", encoding="utf-8")
    with pytest.raises(GraziosoError, match="missing the column"):
        load_rows(path)


@pytest.mark.mongo
def test_validator_refusals_are_mapped_to_lines(writer_shelter, tmp_path):
    """Rows the server refuses are reported by line with the rule, and the good rows are saved."""
    path = write_csv(
        tmp_path,
        [
            # Line 2 is good; lines 3 and 4 pass the importer's checks but break the server's
            # validator; line 5 is good again.
            row(),
            row(**{"": "2", "age_upon_outcome_in_weeks": "-3.5"}),
            row(**{"": "3", "animal_type": "Unicorn"}),
            row(**{"": "4"}),
        ],
    )
    # Two saved, two refused, each refusal named by its file line and the rule it broke.
    report = seed(writer_shelter.database, path, "grazioso_writer")
    assert (report.rows_read, report.inserted) == (4, 2)
    assert [(item.line, item.reason) for item in report.rejected] == [
        (3, "refused by the database: age_upon_outcome_in_weeks failed minimum (value -3.50)"),
        (4, "refused by the database: animal_type failed enum (value 'Unicorn')"),
    ]
    # The record-number counter moved past every number the import handed out.
    assert counters.next_rec_num(writer_shelter.database) >= 5


@pytest.mark.mongo
def test_import_refuses_a_collection_that_has_records(writer_shelter, tmp_path):
    """A second import would mix two copies of the data, so it is refused with the reset command named."""
    path = write_csv(tmp_path, [row()])
    seed(writer_shelter.database, path, "grazioso_writer")
    with pytest.raises(GraziosoError, match="admin reset"):
        seed(writer_shelter.database, path, "grazioso_writer")


@pytest.mark.mongo
def test_the_shelter_file_loads_with_exactly_one_refusal(writer_shelter):
    """The real 10,000-row file loads 9,999 records; line 8056 (A749253) is refused for its dates."""
    report = seed(writer_shelter.database, DEFAULT_CSV, "grazioso_writer")
    assert (report.rows_read, report.inserted, len(report.rejected)) == (10_000, 9_999, 1)
    (refused,) = report.rejected
    assert (refused.line, refused.animal_id) == (8056, "A749253")
    assert "age_upon_outcome_in_weeks failed minimum (value -7.04)" in refused.reason
    assert "date_of_birth is after the outcome datetime" in refused.reason
