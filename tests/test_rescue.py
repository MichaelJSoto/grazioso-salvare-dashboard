"""Tests for the rescue queries: the same animals as CS 340, found through an index (D1, D3).

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.4.0
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Prove three things on the real shelter data: the exact-match breed_tokens queries return the
    same animals as CS 340's regex queries for every profile (25, 19 and 32 dogs, the counts
    recorded in the CS 340 notebook), the server answers them from the rescue_filter index, and
    the aggregation pipelines agree with counting the records by hand.

Decision:
    The full 10,000-row file is imported once for this module, because index behavior and the
    equivalence claim only mean something at the real data size and on the real breed names.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterator

import pytest

from grazioso.explain import explain_find
from grazioso.indexes import INDEXES
from grazioso.repository import AnimalShelter
from grazioso.rescue import RESCUE_PROFILES, cs340_filter, profile_label, rescue_filter
from grazioso.seed import DEFAULT_CSV, seed

from .conftest import settings_for

# Candidate counts printed by the CS 340 notebook's start-up check for its regex queries.
CS340_COUNTS = {"water": 25, "mountain": 19, "disaster": 32}


def test_profiles_become_index_ordered_filters():
    """Each profile filters on type, sex, breed parts and an age range, in the index's key order."""
    built = rescue_filter("water")
    assert list(built) == [key for key, _ in INDEXES["rescue_filter"]["keys"]]
    assert built["breed_tokens"] == {"$in": list(RESCUE_PROFILES["water"].breeds)}
    assert rescue_filter("reset") == {}
    assert profile_label("reset") == "All Animals"


@pytest.fixture(scope="module")
def loaded(accounts) -> Iterator[tuple[AnimalShelter, AnimalShelter]]:
    """Imports the shelter file into the scratch database and yields (writer, dashboard) shelters."""
    writer = AnimalShelter(settings_for(*accounts["writer"]))
    dashboard = AnimalShelter(settings_for(*accounts["dashboard"]))
    writer.collection.delete_many({})
    seed(writer.database, DEFAULT_CSV, writer._settings.username)
    yield writer, dashboard
    writer.collection.delete_many({})
    writer.close()
    dashboard.close()


@pytest.mark.mongo
@pytest.mark.parametrize("key", list(RESCUE_PROFILES))
def test_exact_queries_find_the_same_animals_as_cs340(loaded, key):
    """For each profile, the breed_tokens query returns exactly the records the CS 340 regex returned."""
    _, dashboard = loaded
    regex_hits = {doc["rec_num"] for doc in dashboard.collection.find(cs340_filter(key), {"rec_num": 1})}
    token_hits = {doc["rec_num"] for doc in dashboard.read(rescue_filter(key), {"rec_num": 1, "_id": 0})}
    assert token_hits == regex_hits
    assert len(token_hits) == CS340_COUNTS[key]


@pytest.mark.mongo
@pytest.mark.parametrize("key", list(RESCUE_PROFILES))
def test_rescue_queries_use_the_index(loaded, key):
    """explain() shows an index scan on rescue_filter that examines only the documents it returns."""
    _, dashboard = loaded
    plan = explain_find(dashboard.database, rescue_filter(key))
    assert "IXSCAN" in plan["stages"]
    assert "COLLSCAN" not in plan["stages"]
    assert plan["indexes"] == ["rescue_filter"]
    assert plan["docs_examined"] == plan["returned"] == CS340_COUNTS[key]


@pytest.mark.mongo
def test_cs340_regex_cannot_use_the_index_efficiently(loaded):
    """Without a breed index the regex query scans all 9,999 records (the CS 340 situation)."""
    _, dashboard = loaded
    plan = explain_find(dashboard.database, {"breed": cs340_filter("water")["breed"]})
    assert "COLLSCAN" in plan["stages"]
    assert plan["docs_examined"] == 9_999


@pytest.mark.mongo
@pytest.mark.parametrize("key", ["water", "reset"])
def test_breed_counts_match_counting_by_hand(loaded, key):
    """The aggregation's top breeds and totals equal a Counter over the same records."""
    _, dashboard = loaded
    records = dashboard.read(rescue_filter(key), {"breed": 1, "_id": 0}, limit=1000)
    if key == "reset":
        records = list(dashboard.collection.find({}, {"breed": 1, "_id": 0}))
    expected = Counter(doc["breed"] for doc in records)
    result = dashboard.breed_counts(rescue_filter(key), top=5)
    assert result["animals"] == sum(expected.values())
    assert result["breeds"] == len(expected)
    top = sorted(expected.items(), key=lambda item: (-item[1], item[0]))[:5]
    assert [(row["breed"], row["animals"]) for row in result["top"]] == top


@pytest.mark.mongo
def test_outcome_counts_cover_every_record(loaded):
    """Outcome counts add up to the profile's candidates, and a missing outcome is named."""
    _, dashboard = loaded
    rows = dashboard.outcome_counts(rescue_filter("disaster"))
    assert sum(row["animals"] for row in rows) == CS340_COUNTS["disaster"]
    everything = dashboard.outcome_counts({})
    assert sum(row["animals"] for row in everything) == 9_999
    assert any(row["outcome"] == "Not recorded" for row in everything)
