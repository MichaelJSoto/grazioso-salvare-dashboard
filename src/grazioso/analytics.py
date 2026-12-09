"""Aggregation pipelines: breed and outcome counts computed by MongoDB, so only the totals travel.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.5.3
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    CS 340 counted breeds in Pandas after the server had sent every matching record, all 10,000
    of them on the unfiltered view, to the notebook and then to the browser (finding D1). These
    pipelines do the counting where the data lives and return a few dozen numbers instead.

Decision:
    Plain functions that build pipeline lists, so the stages can be read and tested without a
    server; AnimalShelter runs them with the same allowlisted $match, time limit and error
    handling as every other read. $facet returns the top breeds and the overall totals in one
    round trip. Ties are broken by name so the chart order never changes between two clicks on
    the same filter.
"""

from __future__ import annotations

from typing import Any


def breed_counts_pipeline(match: dict[str, Any], top: int) -> list[dict[str, Any]]:
    """Counts records per breed for `match` and returns the `top` breeds plus the totals.

    Cost on the server is one pass over the matching records, O(m), plus a sort of the distinct
    breeds, O(b log b); with the rescue_filter index the pass covers only the matching records.
    """
    # A pipeline is a list of stages; each stage receives the documents the stage before it output.
    return [
        # Keep only the records the filter matches. As the first stage it can use an index.
        {"$match": match},
        # One output document per breed: _id is the breed and animals counts its records. "$breed"
        # with a leading $ means "the value of the breed field".
        {"$group": {"_id": "$breed", "animals": {"$sum": 1}}},
        # Most common first (-1 is high to low); equal counts in name order (1 is A to Z).
        {"$sort": {"animals": -1, "_id": 1}},
        # $facet runs two pipelines on the same sorted groups and returns both in one document.
        {
            "$facet": {
                # The first `top` breeds, with _id renamed to breed for the chart.
                "top": [{"$limit": top}, {"$project": {"_id": 0, "breed": "$_id", "animals": 1}}],
                # One group over every breed (_id None): how many breeds, and how many animals.
                "totals": [{"$group": {"_id": None, "breeds": {"$sum": 1}, "animals": {"$sum": "$animals"}}}],
            }
        },
    ]


def outcome_counts_pipeline(match: dict[str, Any]) -> list[dict[str, Any]]:
    """Counts records per outcome type for `match`, with a missing outcome shown as "Not recorded"."""
    return [
        {"$match": match},
        # $ifNull puts records with no outcome_type under "Not recorded" instead of a blank group.
        {"$group": {"_id": {"$ifNull": ["$outcome_type", "Not recorded"]}, "animals": {"$sum": 1}}},
        {"$sort": {"animals": -1, "_id": 1}},
        # Rename _id to outcome, so the dashboard reads a plain {"outcome", "animals"} row.
        {"$project": {"_id": 0, "outcome": "$_id", "animals": 1}},
    ]
