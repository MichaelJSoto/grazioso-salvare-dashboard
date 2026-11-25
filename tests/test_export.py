"""Tests for the CSV shortlist: cells that a spreadsheet would run as a formula are neutralized (CWE-1236).

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.5.0
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Prove that a record whose text starts like a formula is exported as plain text, while normal
    text, numbers and dates are exported unchanged.

Decision:
    The output is read back with the csv module, the way a spreadsheet would split it, so a
    quoting mistake would show up as a wrong cell rather than pass unnoticed.
"""

from __future__ import annotations

import csv
import io
from datetime import datetime

import pytest

from grazioso.export import neutralize, to_csv


@pytest.mark.parametrize(
    "dangerous", ['=HYPERLINK("http://x")', "+1+1", "-2+3", "@SUM(A1)", "\tcmd", "\rcmd"]
)
def test_formula_starts_are_prefixed(dangerous):
    """Each formula trigger gets a leading quote, so the spreadsheet shows it as text."""
    assert neutralize(dangerous) == "'" + dangerous


@pytest.mark.parametrize("safe", ["Max", "*Rosa", "Labrador Retriever Mix", "", "2 years"])
def test_ordinary_text_is_unchanged(safe):
    """Shelter names, including the * the shelter adds to given names, pass through."""
    assert neutralize(safe) == safe


def test_numbers_and_dates_are_values_not_text():
    """A negative number stays a number; a date is written in a fixed, sortable form."""
    assert neutralize(-7) == -7
    assert neutralize(datetime(2017, 9, 26, 14, 46)) == "2017-09-26 14:46"


def test_csv_round_trip_keeps_columns_and_neutralizes_cells():
    """The file has the headings and one row per record, with the dangerous name made safe."""
    records = [
        {"rec_num": 1, "name": "=cmd|' /C calc'!A0", "breed": "Beagle"},
        {"rec_num": 2, "breed": "Bloodhound"},
    ]
    text = to_csv(records, ["rec_num", "name", "breed"], ["Record", "Name", "Breed"])
    rows = list(csv.reader(io.StringIO(text)))
    assert rows == [
        ["Record", "Name", "Breed"],
        ["1", "'=cmd|' /C calc'!A0", "Beagle"],
        ["2", "", "Bloodhound"],
    ]
