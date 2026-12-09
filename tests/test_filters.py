"""Tests for the grid filter parser: the grid's filter model becomes an allowlisted filter or a clear message.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.5.3
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Prove that what staff set in the grid's column filters becomes a typed, allowlisted MongoDB
    filter, and that anything else, including a model crafted by hand to smuggle an operator or
    a second condition in, is refused with a message the status line can show.

Decision:
    The inputs have the exact shape AG Grid sends in getRowsRequest.filterModel, so the tests
    cover what the browser really sends; the hostile ones are what a person editing that request
    could send instead.
"""

from __future__ import annotations

from datetime import datetime

import pytest

from grazioso.app.views import TABLE_COLUMNS
from grazioso.errors import InvalidQueryError
from grazioso.filters import combine, parse_filter_model
from grazioso.query import Contains, build_query
from grazioso.rescue import rescue_filter


def parse(model: object) -> dict:
    """Parses `model` with the dashboard's own column list."""
    return parse_filter_model(model, TABLE_COLUMNS)


def text(kind: str, value: object) -> dict:
    """A text filter entry as the grid sends it."""
    return {"filterType": "text", "type": kind, "filter": value}


def test_no_filters_means_no_extra_conditions():
    """An empty or missing filter model adds nothing."""
    assert parse({}) == {}
    assert parse(None) == {}


def test_text_filters_become_escaped_searches_or_exact_matches():
    """ "contains" searches for the text as typed; "equals" and "notEqual" compare exactly."""
    assert parse({"breed": text("contains", "lab")}) == {"breed": Contains("lab")}
    assert parse({"name": text("equals", "Max")}) == {"name": {"$eq": "Max"}}
    assert parse({"color": text("notEqual", "Black")}) == {"color": {"$ne": "Black"}}


def test_number_filters_are_typed():
    """A number column compares numbers, and inRange becomes both bounds."""
    assert parse({"rec_num": {"filterType": "number", "type": "greaterThanOrEqual", "filter": 100}}) == {
        "rec_num": {"$gte": 100}
    }
    assert parse({"rec_num": {"filterType": "number", "type": "inRange", "filter": 10, "filterTo": 20}}) == {
        "rec_num": {"$gte": 10, "$lte": 20}
    }


def test_date_filters_cover_whole_days():
    """An outcome date of September 26, 2017 matches the whole day; a range includes its last day."""
    # One day becomes midnight to the next midnight.
    day = {"filterType": "date", "type": "equals", "dateFrom": "2017-09-26 00:00:00", "dateTo": None}
    assert parse({"datetime": day}) == {
        "datetime": {"$gte": datetime(2017, 9, 26), "$lt": datetime(2017, 9, 27)}
    }
    # A range runs to the end of its last day, so January 31 is included.
    span = {"filterType": "date", "type": "inRange", "dateFrom": "2017-01-01", "dateTo": "2017-01-31"}
    assert parse({"datetime": span}) == {
        "datetime": {"$gte": datetime(2017, 1, 1), "$lt": datetime(2017, 2, 1)}
    }


# Requests a hand-edited browser could send. Each name maps to (filter model, words the refusal
# message must contain).
HOSTILE = {
    # Columns and operators the grid never offers.
    "column outside the grid": (
        {"location_lat": {"filterType": "number", "type": "equals", "filter": 30}},
        "cannot be filtered",
    ),
    "operator as a column": ({"$where": text("contains", "x")}, "cannot be filtered"),
    # Shapes the parser does not take: two conditions at once, or a regular expression.
    "two conditions": (
        {
            "name": {
                "filterType": "text",
                "operator": "OR",
                "conditions": [text("contains", "a"), text("contains", "b")],
            }
        },
        "one filter condition",
    ),
    "regex type": ({"breed": text("regex", ".*")}, "characters of text"),
    # Values of the wrong type, kind or size for their column.
    "object as text": ({"breed": text("contains", {"$ne": ""})}, "characters of text"),
    "text where a number belongs": (
        {"rec_num": {"filterType": "number", "type": "equals", "filter": "1"}},
        "needs a number",
    ),
    "boolean as a number": (
        {"rec_num": {"filterType": "number", "type": "equals", "filter": True}},
        "needs a number",
    ),
    "fraction as a record number": (
        {"rec_num": {"filterType": "number", "type": "equals", "filter": 1.5}},
        "whole number",
    ),
    "wrong filter kind": (
        {"breed": {"filterType": "number", "type": "equals", "filter": 1}},
        "that kind of filter",
    ),
    "bad date": (
        {"datetime": {"filterType": "date", "type": "equals", "dateFrom": "yesterday"}},
        "needs a date",
    ),
    "oversized text": ({"breed": text("contains", "x" * 51)}, "characters of text"),
    "not a dictionary": (["breed"], "could not be read"),
}


@pytest.mark.parametrize(("model", "message"), HOSTILE.values(), ids=HOSTILE.keys())
def test_hostile_models_are_refused_with_a_message(model, message):
    """Unknown columns, smuggled operators, combined conditions and wrong types are refused, not sent."""
    with pytest.raises(InvalidQueryError, match=message):
        parse(model)


def test_profile_and_grid_filters_combine_and_still_build():
    """The grid narrows a rescue profile; the result stays unbuilt so AnimalShelter builds it once.

    The first version built it here and again in AnimalShelter, and the second pass refused the
    escaped $regex the first had made; the browser test of the Name filter caught it.
    """
    joined = combine(rescue_filter("water"), parse({"name": text("contains", "ros")}))
    assert joined["name"] == Contains("ros")
    assert joined["sex_upon_outcome"] == "Intact Female"
    assert build_query(joined)["name"] == {"$regex": "ros", "$options": "i"}


def test_contradicting_the_profile_is_explained():
    """Asking a female-only profile for males gets a message instead of an empty table."""
    with pytest.raises(InvalidQueryError, match="already sets Sex at Outcome"):
        combine(rescue_filter("water"), {"sex_upon_outcome": {"$eq": "Intact Male"}})
