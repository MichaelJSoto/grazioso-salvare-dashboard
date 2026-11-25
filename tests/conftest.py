"""Shared fixtures: the owner's connection, a scratch database with its own accounts, and the skip rule.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.1.0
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

import pytest
from pymongo import MongoClient

from grazioso import admin
from grazioso.config import DbSettings, connect, load_env_file, load_settings
from grazioso.errors import GraziosoError
from grazioso.repository import AnimalShelter

TEST_DB = os.environ.get("GRAZIOSO_TEST_DATABASE", "aac_test")
REQUIRE_MONGO = os.environ.get("GRAZIOSO_REQUIRE_MONGO") == "1"

load_env_file()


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
        auth_source=TEST_DB,
    )


@pytest.fixture
def writer_shelter(accounts: dict[str, tuple[str, str]]) -> Iterator[AnimalShelter]:
    """An AnimalShelter logged in as the writer account, with the animals emptied after each test."""
    with AnimalShelter(settings_for(*accounts["writer"])) as shelter:
        yield shelter
        shelter.collection.delete_many({})


@pytest.fixture
def dashboard_shelter(accounts: dict[str, tuple[str, str]]) -> Iterator[AnimalShelter]:
    """An AnimalShelter logged in as the read-only dashboard account."""
    with AnimalShelter(settings_for(*accounts["dashboard"])) as shelter:
        yield shelter
