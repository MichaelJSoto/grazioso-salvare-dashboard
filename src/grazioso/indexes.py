"""The indexes the dashboard's queries need, created in code and nothing more.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.5.3
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Close finding D3: CS 340 created no index anywhere, so every rescue filter scanned all 10,000
    records. Indexes now exist because this module creates them, so a new server, a test database
    and CI all get the same ones.

Decision:
    Three indexes, each tied to a query that runs often, because every index makes every insert
    and update slower and takes memory (scripts/evidence.py measures both). rescue_filter follows
    MongoDB's Equality, Sort, Range guideline: the fields matched exactly (animal type, sex, breed
    parts) come first and the age range comes last, so the index narrows to the matching breeds
    before it reads a range of ages. A rescue profile returns a few dozen records at most, so the
    sort is left to memory rather than adding a sort key to the index. rec_num_unique serves the
    unfiltered view's default sort and paging as well as guarding uniqueness, and animal_id serves
    staff looking up one animal.
"""

from __future__ import annotations

from pymongo.database import Database

from grazioso.counters import UNIQUE_INDEX

# Each key is (field, 1). The 1 means ascending order; for exact matches and ranges the direction
# makes no difference, so every key uses 1.
INDEXES: dict[str, dict] = {
    # A compound index: one sorted list of all four fields, in this order. The rescue queries use
    # all four; MongoDB could also use it for a query on just the first field, or the first two.
    "rescue_filter": {
        "keys": [
            ("animal_type", 1),  # exact match: "Dog"
            ("sex_upon_outcome", 1),  # exact match: the profile's sex
            # $in on the breed parts. breed_tokens holds a list, so MongoDB stores one index entry
            # per part (a multikey index) and a mix is found under each of its breeds.
            ("breed_tokens", 1),
            ("age_upon_outcome_in_weeks", 1),  # the age range comes last
        ],
    },
    # unique=True makes the server refuse a second record with the same number.
    UNIQUE_INDEX: {"keys": [("rec_num", 1)], "unique": True},
    # Staff looking up one animal by its shelter ID.
    "animal_id": {"keys": [("animal_id", 1)]},
}


def ensure_indexes(database: Database) -> list[str]:
    """Creates any missing index on animals and returns the index names; needs the owner's dbAdmin role.

    create_index does nothing when an identical index already exists, so this is safe to rerun.
    """
    collection = database["animals"]
    for name, spec in INDEXES.items():
        collection.create_index(spec["keys"], name=name, unique=spec.get("unique", False))
    return sorted(INDEXES)
