"""Tests for atomic record numbers: concurrent writers never share a number (D6).

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.5.3
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Prove the race in CS 340's read-the-highest-then-add-one design is gone: many threads
    creating records at the same moment all receive different, consecutive numbers, and a
    duplicate number is refused by the unique index even when the counter is bypassed.

Decision:
    Real threads against the real server, because a race cannot be shown with a mock. Each
    thread opens its own AnimalShelter, as separate dashboard and import processes would.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

import pytest

from grazioso import counters
from grazioso.errors import DuplicateRecordError
from grazioso.repository import AnimalShelter

from .conftest import animal, settings_for

pytestmark = pytest.mark.mongo

THREADS = 8
PER_THREAD = 15


def test_concurrent_creates_get_unique_consecutive_numbers(writer_shelter, accounts):
    """8 threads creating 15 records each get 120 different numbers with no gaps."""
    # Taking one number shows where the counter stands; the threads' numbers must follow it.
    start = counters.next_rec_num(writer_shelter.database) + 1

    def create_batch(thread: int) -> list[int]:
        """Creates PER_THREAD records on this thread's own connection and returns their numbers."""
        with AnimalShelter(settings_for(*accounts["writer"])) as shelter:
            return [shelter.create(animal(animal_id=f"A8{thread:02d}{n:03d}")) for n in range(PER_THREAD)]

    with ThreadPoolExecutor(THREADS) as pool:
        numbers = [n for batch in pool.map(create_batch, range(THREADS)) for n in batch]
    assert len(numbers) == len(set(numbers)) == THREADS * PER_THREAD
    assert sorted(numbers) == list(range(start, start + THREADS * PER_THREAD))


def test_duplicate_number_is_refused_by_the_unique_index(writer_shelter):
    """A caller that supplies a number already in use gets DuplicateRecordError, not a second record."""
    rec_num = writer_shelter.create(animal())
    with pytest.raises(DuplicateRecordError):
        writer_shelter.create(animal(rec_num=rec_num, animal_id="A799999"))
    assert writer_shelter.count({"rec_num": rec_num}) == 1


def test_raise_floor_only_moves_the_counter_up(writer_shelter):
    """After an import the counter continues past the highest number, and an older floor is ignored."""
    db = writer_shelter.database
    current = counters.next_rec_num(db)
    counters.raise_floor(db, current + 500)
    counters.raise_floor(db, 3)
    assert counters.next_rec_num(db) == current + 501
