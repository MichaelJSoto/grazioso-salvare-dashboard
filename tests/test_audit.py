"""Tests for the insert-only audit log: every change is recorded, and the writer cannot rewrite it.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.1.0
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Prove that each create, update and delete leaves an entry naming the account, the action and
    the records, that only the owner can read the entries, and that a malformed entry is refused
    by the collection's validator.

Decision:
    The entries are read back with the owner's auditReader role, the same way an administrator
    would review them, rather than through a test-only shortcut.
"""

from __future__ import annotations

import pytest
from pymongo.errors import OperationFailure, WriteError

from grazioso import audit
from grazioso.errors import InvalidRequestError

from .conftest import TEST_DB

DOG = {"rec_num": 4100, "animal_id": "A704100", "animal_type": "Dog", "breed": "Rottweiler"}


def entries_for(owner_client, rec_num: int) -> list[dict]:
    """Returns the audit entries that name `rec_num`, oldest first, read as the owner."""
    return list(owner_client[TEST_DB][audit.COLLECTION].find({"ids": rec_num}, {"_id": 0}).sort("at", 1))


def test_summaries_are_compact_and_capped():
    """Lookups are stored as sorted, compact JSON and cut to MAX_TEXT characters."""
    assert audit.summarize({"b": 1, "a": "x"}) == '{"a":"x","b":1}'
    assert len(audit.summarize({"breed": "x" * 2000})) == audit.MAX_TEXT


def test_unknown_actions_are_refused():
    """Only create, update and delete can be recorded."""
    with pytest.raises(ValueError, match="Unknown audit action"):
        audit.build_entry(actor="x", action="drop", target="animals", count=0, ids=[])


@pytest.mark.mongo
def test_each_change_is_recorded_with_the_account(writer_shelter, owner_client):
    """Create, update and delete each add one entry naming the writer account and the record."""
    writer_shelter.create(dict(DOG))
    writer_shelter.update({"rec_num": 4100}, {"name": "Duke"})
    writer_shelter.delete({"rec_num": 4100})
    trail = entries_for(owner_client, 4100)
    assert [entry["action"] for entry in trail] == ["create", "update", "delete"]
    assert {entry["actor"] for entry in trail} == {"grazioso_writer"}
    assert trail[1]["changes"] == '{"$set":{"name":"Duke"}}'
    assert trail[2]["lookup"] == '{"rec_num":4100}'


@pytest.mark.mongo
def test_writer_and_dashboard_cannot_read_or_rewrite_the_log(writer_shelter, dashboard_shelter):
    """The writer may append but not read, edit or delete; the dashboard may not even read."""
    writer_shelter.create(dict(DOG, rec_num=4101))
    log = writer_shelter.database[audit.COLLECTION]
    for attempt in (
        lambda: log.find_one({}),
        lambda: log.update_one({}, {"$set": {"actor": "nobody"}}),
        lambda: log.delete_many({}),
        lambda: dashboard_shelter.database[audit.COLLECTION].find_one({}),
    ):
        with pytest.raises(OperationFailure) as refused:
            attempt()
        assert refused.value.code == 13


@pytest.mark.mongo
def test_malformed_entry_is_refused_by_the_validator(writer_shelter):
    """An entry with an unknown action or an extra field fails the audit_log $jsonSchema."""
    entry = audit.build_entry(actor="grazioso_writer", action="create", target="animals", count=1, ids=[1])
    log = writer_shelter.database[audit.COLLECTION]
    with pytest.raises(WriteError) as refused:
        log.insert_one({**entry, "action": "drop"})
    assert refused.value.code == 121
    with pytest.raises(WriteError):
        log.insert_one({**entry, "note": "fields outside the schema are refused"})


@pytest.mark.mongo
def test_change_touching_too_many_records_is_refused(writer_shelter, monkeypatch):
    """A many-record change above MAX_RESULTS is refused before anything is written."""
    monkeypatch.setattr(type(writer_shelter), "MAX_RESULTS", 2)
    for n in range(3):
        writer_shelter.create(dict(DOG, rec_num=4200 + n, animal_id=f"A70420{n}"))
    with pytest.raises(InvalidRequestError, match="more than 2 records"):
        writer_shelter.update({"breed": "Rottweiler"}, {"name": "Rex"}, many=True)
    assert writer_shelter.count({"name": "Rex"}) == 0
