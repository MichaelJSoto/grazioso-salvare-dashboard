"""Tests for password generation and the .env writer used by `admin bootstrap` and `admin setup`.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.0.0
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Prove that generated passwords are long, random and always include a reserved URI character,
    and that writing them to .env keeps them intact and keeps every other line.

Decision:
    The round trip goes through python-dotenv itself, the same reader load_env_file() uses, so a
    quoting mistake would show up here rather than as a failed login.
"""

from __future__ import annotations

from dotenv import dotenv_values

from grazioso.admin import ALPHABET, RESERVED, generate_password, write_env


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
