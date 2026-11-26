"""Tests for AnimalShelter against a real MongoDB server with authentication on (D5, D9, D12).

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.5.2
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Prove each CRUD path on a real server, and prove the CS 340 failure mode is gone: a stopped
    database now raises DataAccessError within seconds instead of returning an empty list.

Decision:
    The CS 340 harness swapped MongoDB for an in-memory fake (finding D12), so logins, roles and
    real driver errors were never tested. These tests log in with accounts that admin.provision()
    created, and the outage test points a client at a closed port instead of mocking the driver.
"""

from __future__ import annotations

import time

import pytest
from pymongo import MongoClient
from pymongo.errors import ExecutionTimeout, OperationFailure, ServerSelectionTimeoutError

from grazioso.admin import generate_password, upsert_user
from grazioso.config import connect
from grazioso.errors import DataAccessError, InvalidRequestError, PermissionDeniedError, QueryTimeoutError
from grazioso.repository import AnimalShelter, translate_errors

from .conftest import TEST_DB, animal, settings_for

pytestmark = pytest.mark.mongo

DOGS = [
    animal(rec_num=n, animal_id=f"A{700000 + n}", breed=breed, name=name)
    for n, breed, name in [
        (1, "Labrador Retriever Mix", "Rosa"),
        (2, "Beagle", "Max"),
        (3, "Bloodhound", "Bo"),
    ]
]


def test_create_then_read_round_trip(writer_shelter):
    """A created record can be read back by a lookup, with _id left out by the projection."""
    assert writer_shelter.create(DOGS[0]) == 1
    (found,) = writer_shelter.read({"animal_id": "A700001"}, {"_id": 0})
    assert {key: found[key] for key in ("rec_num", "breed", "name")} == {
        "rec_num": 1,
        "breed": DOGS[0]["breed"],
        "name": "Rosa",
    }
    assert found["breed_tokens"] == ["Labrador Retriever"]
    assert found["datetime"].year == 2017


def test_read_pages_and_sorts_on_the_server(writer_shelter):
    """skip, limit and sort are applied by MongoDB, so only the requested page is returned."""
    for dog in DOGS:
        writer_shelter.create(dog)
    page = writer_shelter.read({}, {"_id": 0, "rec_num": 1}, sort=[("rec_num", -1)], skip=1, limit=1)
    assert page == [{"rec_num": 2}]
    assert writer_shelter.count({"animal_type": "Dog"}) == 3


def test_update_changes_one_record_unless_many_is_asked_for(writer_shelter):
    """The default is one record, the reverse of CS 340, so a broad lookup cannot change thousands."""
    for dog in DOGS:
        writer_shelter.create(dog)
    assert writer_shelter.update({"animal_type": "Dog"}, {"outcome_type": "Transfer"}) == 1
    assert writer_shelter.update({"animal_type": "Dog"}, {"outcome_type": "Transfer"}, many=True) == 2


def test_delete_refuses_an_empty_lookup(writer_shelter):
    """{} means "everything" to MongoDB, so delete refuses it rather than emptying the collection."""
    writer_shelter.create(DOGS[0])
    with pytest.raises(InvalidRequestError, match="empty query"):
        writer_shelter.delete({})
    assert writer_shelter.delete({"animal_id": "A700001"}) == 1


@pytest.mark.parametrize(
    "call",
    [
        lambda s: s.read("animal_type=Dog"),
        lambda s: s.create(None),
        lambda s: s.update({"animal_id": "A1"}, {}),
        lambda s: s.update({}, {"name": "x"}, many=True),
        lambda s: s.update({"animal_id": "A1"}, {"$set": {"name": "x"}, "breed": "y"}),
        lambda s: s.read({}, limit=5000),
    ],
)
def test_bad_arguments_raise_instead_of_printing(writer_shelter, call):
    """Each bad argument raises InvalidRequestError; CS 340 printed a message and returned False or []."""
    with pytest.raises(InvalidRequestError):
        call(writer_shelter)


def test_outage_raises_within_seconds_instead_of_returning_an_empty_list(accounts):
    """A server that cannot be reached is an error, reported in about the 3-second timeout (D5).

    CS 340 returned [] here after the driver's 30-second default, and the dashboard showed an
    empty table that looked exactly like "no matching animals".
    """
    settings = settings_for(*accounts["writer"])
    dead = MongoClient("127.0.0.1", 1, serverSelectionTimeoutMS=settings.server_timeout_ms)
    shelter = AnimalShelter(settings, client=dead)
    start = time.perf_counter()
    with pytest.raises(DataAccessError, match="unavailable"):
        shelter.read({"animal_type": "Dog"})
    assert time.perf_counter() - start < 6
    dead.close()


def test_wrong_password_is_permission_denied(accounts):
    """A refused login raises PermissionDeniedError at connect time, not at the first query."""
    user, _ = accounts["writer"]
    with pytest.raises(PermissionDeniedError):
        connect(settings_for(user, generate_password()))


def test_password_with_reserved_characters_logs_in(owner_client, accounts):
    """An account whose password holds @ : / ? logs in through build_uri() (finding D9)."""
    reserved_password = "p@ss:w/rd?" + generate_password()
    upsert_user(owner_client[TEST_DB], "reserved_chars", reserved_password, [{"role": "read", "db": TEST_DB}])
    with connect(settings_for("reserved_chars", reserved_password)) as client:
        assert client[TEST_DB].command("ping")["ok"] == 1.0
    owner_client[TEST_DB].command("dropUser", "reserved_chars")


def test_repr_names_the_account_but_never_the_password(writer_shelter):
    """The CS 340 rule is kept: printing the object never shows the password."""
    text = repr(writer_shelter)
    assert "grazioso_writer" in text
    assert writer_shelter._settings.password not in text


@pytest.mark.parametrize(
    ("raised", "expected"),
    [
        (ExecutionTimeout("operation exceeded time limit", 50), QueryTimeoutError),
        (OperationFailure("not authorized", 13), PermissionDeniedError),
        (OperationFailure("something else", 2), DataAccessError),
        (ServerSelectionTimeoutError("no servers"), DataAccessError),
    ],
)
def test_driver_errors_become_named_errors(raised, expected):
    """Each driver failure maps to one named exception, which the dashboard words for staff."""
    with pytest.raises(expected), translate_errors("read records"):
        raise raised


def test_server_error_text_stays_out_of_the_exception_message():
    """The server's own message (database names, query details) goes to the log, not to the caller (2.5.2)."""
    server_text = "Executor error during find command: aac.animals :: caused by :: index rescue_filter"
    with pytest.raises(DataAccessError) as raised, translate_errors("read records"):
        raise OperationFailure(server_text, 2, {"errmsg": server_text})
    assert str(raised.value) == "The database could not read records."
