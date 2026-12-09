"""Atomic record numbers: one counter document incremented by the server, backed by a unique index.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.5.3
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Close finding D6. CS 340's next_record_number() read the highest rec_num and added one, and
    create() inserted in a separate call, so two inserts at the same moment could read the same
    highest number and both save it. Nothing stopped the duplicate.

Decision:
    find_one_and_update with $inc on a counters document is a single atomic operation on the
    server: however many writers call it at once, each gets a different number. upsert creates
    the counter on first use. The unique index on animals.rec_num, created with the other
    indexes in grazioso.indexes under the name UNIQUE_INDEX, is the second guard: even a
    program that bypasses the counter cannot save a number that is already taken. Numbers are not
    reused after a delete, which is what staff expect of a record number.
"""

from __future__ import annotations

from pymongo import ReturnDocument
from pymongo.database import Database

COLLECTION = "counters"
ANIMALS_KEY = "animals"
UNIQUE_INDEX = "rec_num_unique"


def next_rec_num(database: Database) -> int:
    """Returns the next record number, reserved atomically on the server. O(1) per call."""
    # Finding the counter, adding one and returning the result happen as one step on the server,
    # so no other caller can read the counter between the read and the add.
    counter = database[COLLECTION].find_one_and_update(
        {"_id": ANIMALS_KEY},  # one counter document per sequence; this one numbers animals
        {"$inc": {"seq": 1}},  # the server adds one to seq
        upsert=True,  # the first call creates the counter, starting at 1
        return_document=ReturnDocument.AFTER,  # hand back the new value, not the old one
    )
    return int(counter["seq"])


def raise_floor(database: Database, highest: int) -> None:
    """Moves the counter up to at least `highest`, so numbers continue after a bulk import.

    $max only ever raises the value, so calling this with an old number can never make the
    counter hand out a number that was already used.
    """
    # $max writes `highest` only when it is larger than the value already stored.
    database[COLLECTION].update_one({"_id": ANIMALS_KEY}, {"$max": {"seq": int(highest)}}, upsert=True)
