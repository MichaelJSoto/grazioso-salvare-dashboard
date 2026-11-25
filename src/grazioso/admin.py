"""Administration commands: create the owner account, provision the database accounts, stop the server.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.0.0
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Set up a MongoDB server that runs with authentication on, using pymongo only (mongosh is not
    needed), and put every generated password in the git-ignored .env file instead of in code.

Decision:
    `bootstrap` creates the first account through MongoDB's localhost exception, which lets a
    client on the same machine create one user on a server that has none, and then closes. That
    account, the owner, can manage users and collections in the shelter databases but is never
    used by the dashboard. `setup` then provisions the application accounts with passwords from
    the secrets module, and running it again rotates those passwords. In CI the container's root
    account stands in for the localhost exception.

Usage:
    python -m grazioso.admin bootstrap     # once, on a new server
    python -m grazioso.admin setup         # create or rotate the application accounts
    python -m grazioso.admin stop          # shut the server down cleanly
"""

from __future__ import annotations

import argparse
import contextlib
import logging
import os
import secrets
import string
import sys
import time
from pathlib import Path

from pymongo import MongoClient
from pymongo.database import Database
from pymongo.errors import AutoReconnect, ConnectionFailure, OperationFailure, PyMongoError

from grazioso.config import DEFAULT_ENV_FILE, PREFIX, connect, load_env_file, load_settings
from grazioso.errors import ConfigError, GraziosoError
from grazioso.logs import configure_logging, register_secret

LOG = logging.getLogger(__name__)

OWNER_USER = "grazioso_owner"
APP_USER = "grazioso_app"
# MongoDB answers createUser for an existing name with this code.
USER_EXISTS = 51003
# Reserved URI characters that must appear in every generated password, so every run proves
# the percent-encoding in config.build_uri (finding D9). No quote, backslash, space or $, which
# a .env parser could misread.
RESERVED = "@:/?"
ALPHABET = string.ascii_letters + string.digits + RESERVED + "#%!&=+-_."


def generate_password(length: int = 32) -> str:
    """Returns a random password from the secrets module with at least one reserved URI character.

    secrets draws from the operating system's cryptographic source, unlike the random module,
    whose output can be predicted from earlier values.
    """
    if length < 16:
        raise ValueError("A database password must be at least 16 characters.")
    chars = [secrets.choice(RESERVED)] + [secrets.choice(ALPHABET) for _ in range(length - 1)]
    secrets.SystemRandom().shuffle(chars)
    password = "".join(chars)
    register_secret(password)
    return password


def write_env(path: Path, updates: dict[str, str]) -> None:
    """Sets KEY='value' lines in a .env file, keeping every other line as it was.

    Values are single-quoted, which python-dotenv reads literally, so "#" or "=" in a password is
    not taken for a comment or a second assignment. On Linux and macOS the file is made readable
    by its owner only; on Windows it inherits the user profile's permissions.
    """
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    remaining = dict(updates)
    for index, line in enumerate(lines):
        key = line.split("=", 1)[0].strip()
        if key in remaining:
            lines[index] = f"{key}='{remaining.pop(key)}'"
    lines += [f"{key}='{value}'" for key, value in remaining.items()]
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    try:
        os.chmod(path, 0o600)
    except OSError:  # pragma: no cover - depends on the file system
        LOG.debug("could not narrow the permissions of %s", path.name)


def upsert_user(db: Database, user: str, password: str, roles: list[dict]) -> None:
    """Creates `user` with `roles`, or resets its password and roles if it already exists.

    Updating instead of failing is what makes `setup` safe to rerun, and rerunning it is how a
    password is rotated.
    """
    try:
        db.command("createUser", user, pwd=password, roles=roles, mechanisms=["SCRAM-SHA-256"])
    except OperationFailure as exc:
        if exc.code != USER_EXISTS:
            raise
        db.command("updateUser", user, pwd=password, roles=roles, mechanisms=["SCRAM-SHA-256"])


def provision(client: MongoClient, database: str) -> dict[str, tuple[str, str]]:
    """Creates the collections and application accounts in `database` and returns their logins.

    Version 2.0.0 has one application account with the built-in readWrite role, the same access
    CS 340's aacuser had. It is a stepping stone: the least-privilege accounts replace it next.
    """
    db = client[database]
    if "animals" not in db.list_collection_names():
        db.create_collection("animals")
    accounts = {"app": (APP_USER, generate_password())}
    upsert_user(db, APP_USER, accounts["app"][1], [{"role": "readWrite", "db": database}])
    return accounts


def teardown(client: MongoClient, database: str) -> None:
    """Removes every user and the data from `database`; the tests use it on their scratch database."""
    db = client[database]
    db.command("dropAllUsersFromDatabase")
    client.drop_database(database)


def _plain_client(host: str, port: int, timeout_ms: int = 3000) -> MongoClient:
    """Returns a client with no login, for ping and for the localhost exception."""
    return MongoClient(host, port, serverSelectionTimeoutMS=timeout_ms, directConnection=True)


def wait_for_server(host: str, port: int, timeout_s: float) -> None:
    """Pings the server until it answers or `timeout_s` passes; ping needs no login.

    CI uses this after starting the container, which takes a few seconds to accept connections.
    """
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            with _plain_client(host, port, 1000) as client:
                client.admin.command("ping")
            return
        except ConnectionFailure as exc:
            if time.monotonic() > deadline:
                raise GraziosoError(f"MongoDB at {host}:{port} did not answer in {timeout_s:.0f} s.") from exc
            time.sleep(1)


def bootstrap(env_file: Path) -> None:
    """Creates the owner account, narrows its roles, and saves its login to `env_file`.

    MongoDB 9.0 lets the localhost exception create a first user only with a user-administrator
    role such as userAdminAnyDatabase, which could grant itself any role on any database. So the
    owner is created with that role, logs in, and immediately replaces it with five narrow ones:
    userAdmin and dbAdmin on the shelter database and its test database, which let it create
    accounts, collections, validators and indexes there, and hostManager, which lets `stop` shut
    the server down. It keeps no role that reads or writes animal records, and the dashboard
    never uses it.
    """
    host = os.environ.get(f"{PREFIX}MONGO_HOST", "127.0.0.1")
    port = int(os.environ.get(f"{PREFIX}MONGO_PORT", "27018"))
    databases = [
        os.environ.get(f"{PREFIX}DATABASE", "aac"),
        os.environ.get(f"{PREFIX}TEST_DATABASE", "aac_test"),
    ]
    root_user = os.environ.get(f"{PREFIX}ROOT_USER")
    if root_user:
        client = MongoClient(
            host,
            port,
            username=root_user,
            password=os.environ.get(f"{PREFIX}ROOT_PASSWORD", ""),
            authSource="admin",
            serverSelectionTimeoutMS=5000,
        )
    else:
        client = _plain_client(host, port)
    roles = [{"role": role, "db": db} for db in databases for role in ("userAdmin", "dbAdmin")]
    roles.append({"role": "hostManager", "db": "admin"})
    password = generate_password()
    first_role = [{"role": "userAdminAnyDatabase", "db": "admin"}]
    with client:
        try:
            client.admin.command(
                "createUser", OWNER_USER, pwd=password, roles=first_role, mechanisms=["SCRAM-SHA-256"]
            )
        except OperationFailure as exc:
            raise GraziosoError(
                "The owner account could not be created. The server already has users, so the "
                f"localhost exception is closed; bootstrap runs once, on a new server ({exc.code})."
            ) from exc
    owner = MongoClient(
        host, port, username=OWNER_USER, password=password, authSource="admin", serverSelectionTimeoutMS=5000
    )
    with owner:
        owner.admin.command("updateUser", OWNER_USER, roles=roles)
    write_env(
        env_file,
        {
            f"{PREFIX}MONGO_HOST": host,
            f"{PREFIX}MONGO_PORT": str(port),
            f"{PREFIX}DATABASE": databases[0],
            f"{PREFIX}OWNER_USER": OWNER_USER,
            f"{PREFIX}OWNER_PASSWORD": password,
        },
    )
    os.environ[f"{PREFIX}OWNER_USER"] = OWNER_USER
    os.environ[f"{PREFIX}OWNER_PASSWORD"] = password
    LOG.info("created %s and saved its login to %s", OWNER_USER, env_file.name)


def setup(env_file: Path) -> None:
    """Provisions the shelter database with the owner account and saves the new logins."""
    owner = load_settings("owner")
    with connect(owner) as client:
        accounts = provision(client, owner.database)
    updates = {}
    for role, (user, password) in accounts.items():
        updates[f"{PREFIX}{role.upper()}_USER"] = user
        updates[f"{PREFIX}{role.upper()}_PASSWORD"] = password
    write_env(env_file, updates)
    LOG.info(
        "provisioned %s with %d account(s); logins saved to %s", owner.database, len(accounts), env_file.name
    )


def stop() -> None:
    """Asks the server to shut down cleanly, which flushes its journal, using the owner account."""
    # The server closes the connection as it stops, which the driver reports as AutoReconnect;
    # here that error is the success case.
    with connect(load_settings("owner")) as client, contextlib.suppress(AutoReconnect):
        client.admin.command("shutdown")
    LOG.info("the server is shutting down")


def main(argv: list[str] | None = None) -> int:
    """Runs one administration command and returns the process exit code."""
    parser = argparse.ArgumentParser(prog="python -m grazioso.admin", description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["bootstrap", "setup", "stop", "wait"])
    parser.add_argument(
        "--env-file", type=Path, default=Path(os.environ.get(f"{PREFIX}ENV_FILE", DEFAULT_ENV_FILE))
    )
    parser.add_argument("--timeout", type=float, default=60, help="seconds `wait` keeps trying")
    args = parser.parse_args(argv)
    configure_logging()
    load_env_file(args.env_file)
    try:
        if args.command == "bootstrap":
            bootstrap(args.env_file)
        elif args.command == "setup":
            setup(args.env_file)
        elif args.command == "stop":
            stop()
        else:
            wait_for_server(
                os.environ.get(f"{PREFIX}MONGO_HOST", "127.0.0.1"),
                int(os.environ.get(f"{PREFIX}MONGO_PORT", "27018")),
                args.timeout,
            )
    except (GraziosoError, ConfigError, PyMongoError) as exc:
        LOG.error("%s failed: %s", args.command, exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
