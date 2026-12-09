"""The privilege matrix: what each account can and cannot do, checked against the real server (D11).

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.5.3
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Prove least privilege with the server's own answers. In CS 340 the read-only dashboard logged
    in as aacuser, which held readWrite on the whole database (finding D11), so a compromised
    dashboard could have changed or deleted every record.

Decision:
    Each cell of the matrix runs one real command as one real account and records whether the
    server allowed it. Asserting the whole matrix at once makes the table in the README and the
    narrative a test result, not a claim: if a role ever gains or loses an action, this fails and
    shows the new matrix.
"""

from __future__ import annotations

from collections.abc import Callable

import pytest
from pymongo import MongoClient
from pymongo.database import Database
from pymongo.errors import OperationFailure

from grazioso.admin import generate_password, upsert_user
from grazioso.config import connect

from .conftest import TEST_DB, raw_animal, settings_for

pytestmark = pytest.mark.mongo

SAMPLE = raw_animal(999999, animal_id="A999999", breed="Beagle")
ACTIONS: dict[str, Callable[[Database], object]] = {
    "read animals": lambda db: db.animals.find_one({}),
    "insert animal": lambda db: db.animals.insert_one(dict(SAMPLE)),
    "update animal": lambda db: db.animals.update_one({"rec_num": 999999}, {"$set": {"name": "X"}}),
    "delete animal": lambda db: db.animals.delete_one({"rec_num": 999999}),
    "read audit log": lambda db: db.audit_log.find_one({}),
    "edit audit log": lambda db: db.audit_log.update_one({}, {"$set": {"actor": "someone else"}}),
    "delete audit log": lambda db: db.audit_log.delete_one({}),
    # The server checks the role before it looks for the collection, so dropping one that does
    # not exist still tests the right, and nothing real is lost when it is allowed.
    "drop a collection": lambda db: db.command("drop", "probe_collection_that_does_not_exist"),
    "create index": lambda db: db.animals.create_index("color", name="probe_index"),
    "create user": lambda db: db.command("createUser", "probe_user", pwd=generate_password(), roles=[]),
}
EXPECTED = {
    "dashboard": {"read animals"},
    "writer": {"read animals", "insert animal", "update animal", "delete animal"},
    "owner": {"read audit log", "drop a collection", "create index", "create user"},
}


def allowed(db: Database) -> set[str]:
    """Runs every action as the account behind `db` and returns the ones the server allowed.

    Only "not authorized" (code 13) counts as refused; any other error means the account was
    allowed to try, which is what the matrix records.
    """
    permitted = set()
    for name, action in ACTIONS.items():
        try:
            action(db)
        except OperationFailure as exc:
            if exc.code == 13:  # MongoDB's "Unauthorized" error code
                continue
        permitted.add(name)
    return permitted


def cleanup(owner_client: MongoClient) -> None:
    """Removes the probe index and probe user an allowed owner action may have created."""
    db = owner_client[TEST_DB]
    if "probe_index" in db.animals.index_information():
        db.animals.drop_index("probe_index")
    if db.command("usersInfo", "probe_user")["users"]:
        db.command("dropUser", "probe_user")


@pytest.mark.parametrize("role", ["dashboard", "writer"])
def test_application_accounts_can_do_only_their_job(accounts, owner_client, role):
    """The dashboard can only read animals; the writer can change animals but cannot touch the audit log."""
    with connect(settings_for(*accounts[role])) as client:
        assert allowed(client[TEST_DB]) == EXPECTED[role]
    cleanup(owner_client)


def test_owner_administers_but_cannot_read_or_change_records(accounts, owner_client):
    """The owner manages accounts and indexes and reviews the audit log, but has no record access."""
    assert allowed(owner_client[TEST_DB]) == EXPECTED["owner"]
    cleanup(owner_client)


def test_cs340_style_account_would_have_had_every_record_right(owner_client, accounts):
    """For contrast: the built-in readWrite role CS 340 used allows every record action at once."""
    secret = generate_password()
    upsert_user(owner_client[TEST_DB], "cs340_style", secret, [{"role": "readWrite", "db": TEST_DB}])
    with connect(settings_for("cs340_style", secret)) as client:
        permitted = allowed(client[TEST_DB])
    owner_client[TEST_DB].command("dropUser", "cs340_style")
    cleanup(owner_client)
    assert {
        "insert animal",
        "update animal",
        "delete animal",
        "edit audit log",
        "delete audit log",
    } <= permitted
