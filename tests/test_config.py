"""Tests for reading settings from the environment and building the connection string (D8, D9).

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.1.0
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Prove that settings come only from the environment, that a missing or malformed value stops
    the program with a message naming the variable, and that no password character can change
    the meaning of the URI.

Decision:
    load_settings() takes an explicit mapping, so these tests need no .env file and no server.
"""

from __future__ import annotations

from urllib.parse import unquote_plus, urlsplit

import pytest

from grazioso.config import build_uri, load_settings
from grazioso.errors import ConfigError

BASE = {
    "GRAZIOSO_MONGO_HOST": "127.0.0.1",
    "GRAZIOSO_MONGO_PORT": "27018",
    "GRAZIOSO_DATABASE": "aac",
    "GRAZIOSO_DASHBOARD_USER": "grazioso_dashboard",
    "GRAZIOSO_DASHBOARD_PASSWORD": "p@ss:w/rd?#%&=+",
}


def test_settings_come_from_the_environment():
    """Every field is read from the variables, and an application account logs in to its own database."""
    settings = load_settings("dashboard", env=BASE)
    assert (settings.host, settings.port, settings.database) == ("127.0.0.1", 27018, "aac")
    assert settings.auth_source == "aac"


def test_owner_logs_in_against_admin():
    """The owner account lives in the admin database, where `admin bootstrap` creates it."""
    env = {**BASE, "GRAZIOSO_OWNER_USER": "grazioso_owner", "GRAZIOSO_OWNER_PASSWORD": "x" * 20}
    assert load_settings("owner", env=env).auth_source == "admin"


@pytest.mark.parametrize("missing", ["GRAZIOSO_DASHBOARD_USER", "GRAZIOSO_DASHBOARD_PASSWORD"])
def test_missing_login_names_the_variable(missing):
    """A missing user or password stops the program with the variable's name, not a driver error."""
    env = {key: value for key, value in BASE.items() if key != missing}
    with pytest.raises(ConfigError, match=missing):
        load_settings("dashboard", env=env)


@pytest.mark.parametrize(
    ("name", "value"),
    [
        ("GRAZIOSO_MONGO_HOST", "db.example.com/?authSource=admin"),
        ("GRAZIOSO_MONGO_HOST", "user:pw@db.example.com"),
        ("GRAZIOSO_MONGO_PORT", "70000"),
        ("GRAZIOSO_MONGO_PORT", "27018; drop"),
        ("GRAZIOSO_DATABASE", "aac/../admin"),
        ("GRAZIOSO_DASHBOARD_USER", "app@admin"),
    ],
)
def test_values_that_could_rewrite_the_uri_are_refused(name, value):
    """A host, port or name that would smuggle URI syntax into the connection string is refused."""
    with pytest.raises(ConfigError):
        load_settings("dashboard", env={**BASE, name: value})


def test_reserved_characters_in_the_password_are_percent_encoded():
    """@ : / ? # % & = + in a password stay inside the password (finding D9).

    The URI is split the way a driver splits it, and the password that comes back out must equal
    the one that went in.
    """
    uri = build_uri(load_settings("dashboard", env=BASE))
    parts = urlsplit(uri)
    assert parts.hostname == "127.0.0.1"
    assert parts.port == 27018
    assert unquote_plus(parts.password) == BASE["GRAZIOSO_DASHBOARD_PASSWORD"]
    assert "authMechanism=SCRAM-SHA-256" in parts.query


def test_cs340_formatting_breaks_on_the_same_password():
    """The CS 340 % formatting puts the raw password in the URI, where "@" and "/" end it early."""
    cs340_template = "mongodb://%s:%s@%s:%d"  # copied from CRUD_Python_Module.py, line 98
    values = ("grazioso_dashboard", BASE["GRAZIOSO_DASHBOARD_PASSWORD"], "127.0.0.1", 27018)
    raw = cs340_template % values
    assert urlsplit(raw).hostname != "127.0.0.1"


def test_repr_never_shows_the_password():
    """Printing or logging a settings object shows the account but not its password."""
    text = repr(load_settings("dashboard", env=BASE))
    assert "grazioso_dashboard" in text
    assert BASE["GRAZIOSO_DASHBOARD_PASSWORD"] not in text


@pytest.mark.parametrize("value", ["99", "abc", "600000"])
def test_timeouts_must_be_in_range(value):
    """A timeout outside 100 ms to 60 s is refused, so a typo cannot make the dashboard hang forever."""
    with pytest.raises(ConfigError, match="GRAZIOSO_SERVER_TIMEOUT_MS"):
        load_settings("dashboard", env={**BASE, "GRAZIOSO_SERVER_TIMEOUT_MS": value})


def test_unknown_role_is_refused():
    """Only the documented account roles can be loaded."""
    with pytest.raises(ConfigError, match="Unknown account role"):
        load_settings("root", env=BASE)
