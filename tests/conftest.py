"""Shared fixtures: the owner's connection, a scratch database with its own accounts, and the skip rule.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.5.3
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Run the data-layer tests against a real MongoDB server with authentication on (finding D12),
    in a scratch database that is created and destroyed by the test run, so the shelter's own
    data is never touched.

Decision:
    Only the owner's login is read from .env. The fixtures provision the scratch database with the
    same admin.provision() the real setup uses, so every account and role the tests log in with
    was created by production code, with fresh random passwords that live only in memory. On a
    laptop without the server, the database tests are skipped with the reason; in CI,
    GRAZIOSO_REQUIRE_MONGO=1 turns that skip into a failure, so CI can never pass by skipping.
"""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import datetime
from typing import Any

import pytest
from pymongo import MongoClient

from grazioso import admin
from grazioso.config import DbSettings, connect, load_env_file, load_settings
from grazioso.errors import GraziosoError
from grazioso.fields import breed_tokens
from grazioso.repository import AnimalShelter
from grazioso.seed import DEFAULT_CSV, seed

TEST_DB = os.environ.get("GRAZIOSO_TEST_DATABASE", "aac_test")
REQUIRE_MONGO = os.environ.get("GRAZIOSO_REQUIRE_MONGO") == "1"

load_env_file()


def animal(**overrides: Any) -> dict[str, Any]:
    """Returns a complete, valid record for AnimalShelter.create(), with any field overridden.

    Since version 2.3.0 the server's validator refuses partial records, so every test builds its
    records here and changes only the fields it is about.
    """
    record: dict[str, Any] = {
        "animal_id": "A700000",
        "name": "Rosa",
        "animal_type": "Dog",
        "breed": "Labrador Retriever Mix",
        "color": "Black",
        "sex_upon_outcome": "Intact Female",
        "age_upon_outcome": "1 year",
        "age_upon_outcome_in_weeks": 52.0,
        "date_of_birth": datetime(2016, 1, 1),
        "datetime": datetime(2017, 1, 1, 9, 30),
        "outcome_type": "Adoption",
        "location_lat": 30.5,
        "location_long": -97.5,
    }
    record.update(overrides)
    return record


def raw_animal(rec_num: int, **overrides: Any) -> dict[str, Any]:
    """Returns a valid record for a raw driver insert, which must carry rec_num and breed_tokens itself."""
    record = animal(rec_num=rec_num, **overrides)
    record["breed_tokens"] = breed_tokens(record["breed"])
    return record


@pytest.fixture(scope="session")
def owner_client() -> Iterator[MongoClient]:
    """Logs in as the owner, or skips the database tests with the reason (fails instead in CI)."""
    try:
        client = connect(load_settings("owner"))
    except GraziosoError as exc:
        if REQUIRE_MONGO:
            pytest.fail(f"CI requires MongoDB, but the owner could not log in: {exc}")
        pytest.skip(f"MongoDB tests need the server from scripts/start_mongod.ps1 and a .env: {exc}")
    yield client
    client.close()


@pytest.fixture(scope="session")
def accounts(owner_client: MongoClient) -> Iterator[dict[str, tuple[str, str]]]:
    """Provisions the scratch database once per run and removes it, users included, afterward."""
    admin.teardown(owner_client, TEST_DB)
    created = admin.provision(owner_client, TEST_DB)
    yield created
    admin.teardown(owner_client, TEST_DB)


def settings_for(user: str, password: str) -> DbSettings:
    """Builds settings for an account in the scratch database, on the server .env points to."""
    base = load_settings("owner")
    return DbSettings(
        host=base.host,
        port=base.port,
        database=TEST_DB,
        username=user,
        password=password,
        # provision() creates the test accounts in the scratch database, so they log in there.
        auth_source=TEST_DB,
    )


@pytest.fixture
def writer_shelter(accounts: dict[str, tuple[str, str]]) -> Iterator[AnimalShelter]:
    """An AnimalShelter logged in as the writer account, with the animals emptied after each test."""
    with AnimalShelter(settings_for(*accounts["writer"])) as shelter:
        yield shelter
        # An empty filter matches every record; the raw driver call is used because
        # AnimalShelter.delete() refuses an empty lookup on purpose.
        shelter.collection.delete_many({})


@pytest.fixture
def dashboard_shelter(accounts: dict[str, tuple[str, str]]) -> Iterator[AnimalShelter]:
    """An AnimalShelter logged in as the read-only dashboard account."""
    with AnimalShelter(settings_for(*accounts["dashboard"])) as shelter:
        yield shelter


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
