"""Database settings from the environment, a safely encoded connection string, and the connect step.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.5.3
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Keep every password out of the code (finding D8, CWE-798) and build the MongoDB URI so that
    no character in a user name or password can change its meaning (finding D9). In CS 340 the
    password was typed into the notebook and the URI was assembled with % formatting.

Decision:
    Settings come from environment variables, with a git-ignored .env file as the local
    fallback, because a hosting platform or a CI secret store sets the same variables, so the
    code does not change between a laptop and a server. Each account is loaded by its role
    name, so a process asks only for the account it needs. The host, port and database name are
    checked against strict patterns before they reach the URI, because a value such as
    "db.example.com/?authSource=x" would otherwise rewrite the connection. The user name and
    password are percent-encoded with urllib.parse.quote_plus, as the PyMongo documentation
    requires for "@", ":", "/" and the other reserved characters.
"""

from __future__ import annotations

import logging
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import quote_plus

from dotenv import load_dotenv
from pymongo import MongoClient
from pymongo.errors import OperationFailure, PyMongoError

from grazioso.errors import ConfigError, DataAccessError, PermissionDeniedError
from grazioso.logs import register_secret

LOG = logging.getLogger(__name__)

PREFIX = "GRAZIOSO_"
# owner: manages accounts, collections and indexes; never reads or writes records.
# writer: the import tool and any record change; can append to the audit log but not read it.
# dashboard: reads the animals collection and nothing else.
ROLES = ("owner", "writer", "dashboard")
# The owner account is created in the admin database by `admin bootstrap`; application accounts
# live in the database they work on, so a login is scoped to that database.
OWNER_AUTH_SOURCE = "admin"
DEFAULT_ENV_FILE = Path(__file__).resolve().parents[2] / ".env"

_HOST = re.compile(r"^[A-Za-z0-9](?:[A-Za-z0-9.-]{0,251}[A-Za-z0-9])?$")
_NAME = re.compile(r"^[A-Za-z0-9_-]{1,63}$")


@dataclass(frozen=True)
class DbSettings:
    """Everything needed to open one account's connection.

    The password is excluded from repr(), so printing or logging a settings object never shows it.
    """

    host: str
    port: int
    database: str
    username: str
    password: str = field(repr=False)
    auth_source: str
    server_timeout_ms: int = 3000
    query_timeout_ms: int = 2000


def load_env_file(path: Path | None = None) -> None:
    """Loads KEY=value lines from the .env file into os.environ without overriding real variables.

    Variables already set by the shell or by CI win, so a deployment can override the file.
    A missing file is not an error: CI sets every variable directly.
    """
    env_file = path or Path(os.environ.get(f"{PREFIX}ENV_FILE", DEFAULT_ENV_FILE))
    if env_file.is_file():
        load_dotenv(env_file, override=False)


def _required(env: Mapping[str, str], name: str) -> str:
    """Returns a non-empty variable or raises a ConfigError that names it, never its value."""
    value = env.get(name, "").strip()
    if not value:
        raise ConfigError(
            f"{name} is not set. Run `python -m grazioso.admin setup` to create the accounts and "
            "the .env file, or set the variable in the environment."
        )
    return value


def _bounded_int(env: Mapping[str, str], name: str, default: int, low: int, high: int) -> int:
    """Reads an optional whole number and refuses one outside [low, high]."""
    raw = env.get(name, "").strip()
    if not raw:
        return default
    if not raw.isdigit() or not low <= int(raw) <= high:
        raise ConfigError(f"{name} must be a whole number from {low} to {high}.")
    return int(raw)


def load_settings(
    role: str, *, database: str | None = None, env: Mapping[str, str] | None = None
) -> DbSettings:
    """Builds the settings for one account role from the environment.

    Args:
        role: One of ROLES. The variables read are GRAZIOSO_<ROLE>_USER and _PASSWORD.
        database: Overrides GRAZIOSO_DATABASE, which the tests use to work in a scratch database.
        env: A mapping to read instead of os.environ, so the rules can be tested without a .env.

    Raises:
        ConfigError: A variable is missing, or the host, port or a name breaks its pattern.
    """
    if role not in ROLES:
        raise ConfigError(f"Unknown account role {role!r}; expected one of {', '.join(ROLES)}.")
    env = os.environ if env is None else env
    host = env.get(f"{PREFIX}MONGO_HOST", "127.0.0.1").strip()
    if not _HOST.match(host):
        raise ConfigError(f"{PREFIX}MONGO_HOST must be a plain host name or IP address.")
    port = _bounded_int(env, f"{PREFIX}MONGO_PORT", 27018, 1, 65535)
    database = database or env.get(f"{PREFIX}DATABASE", "aac").strip()
    username = _required(env, f"{PREFIX}{role.upper()}_USER")
    for label, value in (("database", database), ("user", username)):
        if not _NAME.match(value):
            raise ConfigError(f"The {label} name may use only letters, digits, _ and -, up to 63.")
    password = _required(env, f"{PREFIX}{role.upper()}_PASSWORD")
    register_secret(password)
    return DbSettings(
        host=host,
        port=port,
        database=database,
        username=username,
        password=password,
        auth_source=OWNER_AUTH_SOURCE if role == "owner" else database,
        server_timeout_ms=_bounded_int(env, f"{PREFIX}SERVER_TIMEOUT_MS", 3000, 100, 60000),
        query_timeout_ms=_bounded_int(env, f"{PREFIX}QUERY_TIMEOUT_MS", 2000, 100, 60000),
    )


def build_uri(settings: DbSettings) -> str:
    """Returns the mongodb:// connection string with the user name and password percent-encoded.

    quote_plus turns "@" into %40, ":" into %3A and "/" into %2F, so a password such as
    "p@ss:w/rd?" stays one value instead of ending the user info early (finding D9).
    SCRAM-SHA-256 is named explicitly, so the driver never falls back to the older SHA-1 method.
    """
    user = quote_plus(settings.username)
    password = quote_plus(settings.password)
    # authSource names the database the account was created in, which is where it logs in.
    return (
        f"mongodb://{user}:{password}@{settings.host}:{settings.port}/"
        f"?authSource={settings.auth_source}&authMechanism=SCRAM-SHA-256"
    )


def connect(settings: DbSettings) -> MongoClient:
    """Opens a client and pings the server, so a bad password or a stopped server fails here.

    MongoClient connects lazily, so without the ping the first failure would surface at the
    first query, far from its cause (the reason the CS 340 module pinged too). The server
    selection timeout is three seconds instead of the driver's thirty, so the dashboard reports
    an outage while the user is still looking at it.

    Raises:
        PermissionDeniedError: The server refused the user name or password.
        DataAccessError: The server could not be reached.
    """
    client: MongoClient = MongoClient(
        build_uri(settings),
        serverSelectionTimeoutMS=settings.server_timeout_ms,
        connectTimeoutMS=settings.server_timeout_ms,
        # The name appears in the server's log, so an administrator can tell which program connected.
        appname="grazioso-dashboard",
        # Dates come back marked as UTC, the time zone MongoDB stores them in.
        tz_aware=True,
    )
    try:
        # ping is the lightest command there is; sending it makes the client connect and log in now.
        client.admin.command("ping")
    except OperationFailure as exc:
        client.close()
        LOG.warning("MongoDB refused the login for %s on %s", settings.username, settings.database)
        raise PermissionDeniedError(f"MongoDB refused the login for {settings.username}.") from exc
    except PyMongoError as exc:
        client.close()
        LOG.error("MongoDB at %s:%s is unavailable: %s", settings.host, settings.port, exc)
        raise DataAccessError(
            f"The database at {settings.host}:{settings.port} is unavailable. Is it running?"
        ) from exc
    return client
