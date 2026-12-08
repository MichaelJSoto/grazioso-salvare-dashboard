"""Tests for the allowlist query builder: injected operators are refused before anything is sent (D10).

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.5.3
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Prove that every NoSQL injection payload in the table below is refused by build_query(), and
    that the filters the dashboard really sends still pass unchanged.

Decision:
    A table of payloads instead of one test per payload, so adding a new attack is one line. The
    table covers the classic operator injections (OWASP's examples use $ne and $gt to bypass a
    login and $where to run code), JavaScript execution, type confusion, oversized input and
    field names that are not on the allowlist. None of these tests needs a server: the point is
    that the request never reaches one.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from grazioso.errors import InvalidQueryError, InvalidRequestError
from grazioso.query import Contains, build_query, build_update, check_document, check_projection, check_sort

# Filters an attacker could send in place of a real one, each named for the attack it tries.
PAYLOADS = {
    # Server-side JavaScript, which could run code or stall the server.
    "$where with JavaScript": {"$where": "sleep(5000) || true"},
    "$where as a function": {"$where": "function() { return true; }"},
    "$function in $expr": {
        "$expr": {"$function": {"body": "function(){return 1}", "args": [], "lang": "js"}}
    },
    "$expr comparison": {"$expr": {"$gt": ["$age_upon_outcome_in_weeks", 0]}},
    "$or around a $where": {"$or": [{"breed": "Beagle"}, {"$where": "true"}]},
    # Caller-supplied regular expressions, which can match everything or run for minutes.
    "$regex from the caller": {"breed": {"$regex": ".*"}},
    "catastrophic regex": {"name": {"$regex": "(a+)+$"}},
    # Operators slipped in as values, the classic way past a login check.
    "$ne login bypass": {"animal_id": {"$ne": None}},
    "$gt empty-string bypass": {"name": {"$gt": {"$where": "1"}}},
    "operator as the value": {"breed": {"$where": "true"}},
    "unknown operator": {"rec_num": {"$mod": [2, 0]}},
    "$exists probe": {"name": {"$exists": True}},
    # Fields and paths outside the allowlist.
    "unknown field": {"password": "x"},
    "dotted field path": {"breed.0": "B"},
    # Values of the wrong type, including True posing as the number 1.
    "wrong type for the field": {"rec_num": "1"},
    "boolean posing as a number": {"rec_num": True},
    "list where a value belongs": {"breed": ["Beagle", "Bloodhound"]},
    "nested document value": {"breed": {"$eq": {"$ne": ""}}},
    # Input too large or too complex to be a real search.
    "oversized string": {"breed": "B" * 500},
    "oversized $in list": {"breed": {"$in": ["B"] * 51}},
    "empty operator document": {"breed": {}},
    "too many conditions": {f"name{i}": "x" for i in range(13)},
}


@pytest.mark.parametrize("payload", PAYLOADS.values(), ids=PAYLOADS.keys())
def test_injection_payloads_are_refused(payload):
    """Each payload raises InvalidQueryError, which is also an InvalidRequestError and a ValueError."""
    with pytest.raises(InvalidQueryError):
        build_query(payload)
    assert issubclass(InvalidQueryError, InvalidRequestError)


@pytest.mark.parametrize("bad", ["animal_type=Dog", None, ["breed", "Beagle"], 42])
def test_filters_must_be_dictionaries(bad):
    """A string, list or None is refused with a message, not passed to the driver."""
    with pytest.raises(InvalidQueryError, match="Filters must be a dictionary"):
        build_query(bad)


def test_rescue_filter_passes_unchanged():
    """The filter shape the dashboard sends (equality, $in and an age range) passes as written."""
    rescue = {
        "animal_type": "Dog",
        "sex_upon_outcome": "Intact Female",
        "breed": {"$in": ["Labrador Retriever Mix", "Newfoundland"]},
        "age_upon_outcome_in_weeks": {"$gte": 26.0, "$lte": 156.0},
    }
    assert build_query(rescue) == rescue
    assert build_query({}) == {}


def test_contains_becomes_an_escaped_pattern():
    """Text search is escaped by code, so regex characters in the text match only themselves."""
    built = build_query({"name": Contains("a.*(b")})
    assert built == {"name": {"$regex": r"a\.\*\(b", "$options": "i"}}


@pytest.mark.parametrize("text", ["", "x" * 51])
def test_contains_text_is_length_limited(text):
    """An empty search or one longer than 50 characters is refused."""
    with pytest.raises(InvalidQueryError, match="Text search"):
        build_query({"breed": Contains(text)})


def test_contains_only_applies_to_text_fields():
    """A text search on a number field is refused instead of becoming a confusing regex."""
    with pytest.raises(InvalidQueryError, match="Text search"):
        build_query({"rec_num": Contains("1")})


def test_dates_must_be_datetimes():
    """Date fields compare against real datetimes, not strings that sort differently."""
    when = datetime(2017, 1, 1, tzinfo=UTC)
    assert build_query({"datetime": {"$gte": when}}) == {"datetime": {"$gte": when}}
    with pytest.raises(InvalidQueryError):
        build_query({"datetime": {"$gte": "2017-01-01"}})


def test_projection_and_sort_use_known_fields_only():
    """Projection and sort follow the same allowlist as the filter."""
    assert check_projection({"_id": 0, "breed": 1}) == {"_id": 0, "breed": 1}
    assert check_sort([("rec_num", -1)]) == [("rec_num", -1)]
    for bad_projection in ({"$where": 1}, {"breed": 2}, {}):
        with pytest.raises(InvalidQueryError):
            check_projection(bad_projection)
    for bad_sort in ([("$natural", 1)], [("breed", 0)], "breed", []):
        with pytest.raises(InvalidQueryError):
            check_sort(bad_sort)


def test_updates_may_only_set_or_unset_writable_fields():
    """Plain fields become $set; $inc, $rename, identity fields and required removals are refused."""
    assert build_update({"name": "Duke"}) == {"$set": {"name": "Duke"}}
    assert build_update({"$unset": {"name": ""}}) == {"$unset": {"name": ""}}
    refused = [
        {"$inc": {"age_upon_outcome_in_weeks": 1}},
        {"$rename": {"name": "alias"}},
        {"rec_num": 5},
        {"animal_id": "A1"},
        {"$unset": {"breed": ""}},
        {"$set": {"name": "x"}, "breed": "y"},
        {"$set": {"$where": "1"}},
        {},
    ]
    for change in refused:
        with pytest.raises(InvalidQueryError):
            build_update(change)


def test_new_records_may_hold_only_known_fields():
    """A record with an unknown or $-prefixed field is refused; its breed parts are derived, not accepted."""
    checked = check_document({"animal_id": "A1", "breed": "Beagle Mix/Basset Hound"})
    assert checked == {
        "animal_id": "A1",
        "breed": "Beagle Mix/Basset Hound",
        "breed_tokens": ["Beagle", "Basset Hound"],
    }
    for record in ({"$where": "1"}, {"is_admin": True}, {"breed": 7}, {}, {"breed_tokens": ["Beagle"]}):
        with pytest.raises(InvalidQueryError):
            check_document(record)
