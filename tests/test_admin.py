"""Tests for password generation, the .env writer, and rerunning `admin setup` to rotate passwords.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.1.0
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Prove that generated passwords are long, random and always include a reserved URI character,
    that writing them to .env keeps them intact and keeps every other line, and that setup can be
    rerun on a live database with only the owner's narrow rights.

Decision:
    The round trip goes through python-dotenv itself, the same reader load_env_file() uses, so a
    quoting mistake would show up here rather than as a failed login. The rerun test exists
    because the first version of setup passed every test and still failed on its second real
    run: the tests always started from an empty database, so they never updated an account.
"""

from __future__ import annotations

import pytest
from dotenv import dotenv_values

from grazioso import admin
from grazioso.admin import ALPHABET, RESERVED, generate_password, write_env
from grazioso.config import connect
from grazioso.errors import PermissionDeniedError

from .conftest import TEST_DB, settings_for


def test_generated_passwords_are_long_unique_and_include_a_reserved_character():
    """Each password has 32 characters from the allowed set, at least one of @ : / ?, and no repeats."""
    passwords = {generate_password() for _ in range(50)}
    assert len(passwords) == 50
    for password in passwords:
        assert len(password) == 32
        assert set(password) <= set(ALPHABET)
        assert any(char in RESERVED for char in password)


def test_env_round_trip_keeps_passwords_exact(tmp_path):
    """A password written by write_env() reads back unchanged, even with # = and % in it."""
    env_file = tmp_path / ".env"
    tricky = "a#b=c%d@e:f/g?h" + generate_password()
    write_env(env_file, {"GRAZIOSO_APP_PASSWORD": tricky})
    assert dotenv_values(env_file)["GRAZIOSO_APP_PASSWORD"] == tricky


def test_env_writer_replaces_keys_and_keeps_other_lines(tmp_path):
    """Rerunning setup replaces the old password line and leaves comments and other keys alone."""
    env_file = tmp_path / ".env"
    env_file.write_text(
        "# local settings\nGRAZIOSO_MONGO_PORT='27018'\nGRAZIOSO_APP_PASSWORD='old'\n", encoding="utf-8"
    )
    write_env(env_file, {"GRAZIOSO_APP_PASSWORD": "new-value-123456", "GRAZIOSO_APP_USER": "grazioso_app"})
    values = dotenv_values(env_file)
    assert env_file.read_text(encoding="utf-8").startswith("# local settings\n")
    assert values["GRAZIOSO_MONGO_PORT"] == "27018"
    assert values["GRAZIOSO_APP_PASSWORD"] == "new-value-123456"
    assert values["GRAZIOSO_APP_USER"] == "grazioso_app"


def test_env_writer_removes_retired_keys(tmp_path):
    """Keys passed in `remove` disappear, so a retired account's password does not linger in .env."""
    env_file = tmp_path / ".env"
    env_file.write_text("GRAZIOSO_APP_USER='grazioso_app'\nGRAZIOSO_APP_PASSWORD='old'\n", encoding="utf-8")
    write_env(
        env_file,
        {"GRAZIOSO_WRITER_USER": "grazioso_writer"},
        remove=("GRAZIOSO_APP_USER", "GRAZIOSO_APP_PASSWORD"),
    )
    assert dotenv_values(env_file) == {"GRAZIOSO_WRITER_USER": "grazioso_writer"}


@pytest.mark.mongo
def test_rerunning_setup_rotates_passwords_and_removes_the_old_account(owner_client, accounts):
    """A second provision() succeeds on a live database: old passwords stop working, new ones log in,
    each account keeps exactly its role, and the 2.0.0 read-write account is removed."""
    db = owner_client[TEST_DB]
    admin.upsert_user(db, admin.LEGACY_APP_USER, generate_password(), [{"role": "readWrite", "db": TEST_DB}])
    old = dict(accounts)
    accounts.update(admin.provision(owner_client, TEST_DB))
    with pytest.raises(PermissionDeniedError):
        connect(settings_for(*old["dashboard"]))
    with connect(settings_for(*accounts["dashboard"])) as client:
        assert client[TEST_DB].command("ping")["ok"] == 1.0
    roles = {user["user"]: user["roles"] for user in db.command("usersInfo")["users"]}
    assert roles == {
        "grazioso_dashboard": [{"role": "shelterReader", "db": TEST_DB}],
        "grazioso_writer": [{"role": "shelterWriter", "db": TEST_DB}],
    }
