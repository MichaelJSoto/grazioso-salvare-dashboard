"""Administration commands: create the owner account, provision the database accounts, stop the server.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.5.3
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Set up a MongoDB server that runs with authentication on, using pymongo only (mongosh is not
    needed), give each program an account that can do only its own job (finding D11), and put
    every generated password in the git-ignored .env file instead of in code.

Decision:
    Three tiers, as in a real organization: the owner administers accounts and collections but
    cannot read or change records; the writer changes records and appends to the audit log; the
    dashboard reads animals and nothing else. `bootstrap` creates the owner through MongoDB's
    localhost exception, which lets a client on the same machine create one user on a server
    that has none, and then closes. `setup` provisions the custom roles and the other two
    accounts with passwords from the secrets module, and running it again rotates those
    passwords. In CI the container's root account stands in for the localhost exception.

Usage:
    python -m grazioso.admin bootstrap     # once, on a new server
    python -m grazioso.admin setup         # create or rotate the application accounts
    python -m grazioso.admin reset         # empty animals and counters before a fresh import
    python -m grazioso.admin stop          # shut the server down cleanly
"""

from __future__ import annotations

# Standard library: command-line parsing, password generation, timing and paths.
import argparse
import contextlib
import logging
import os
import secrets
import string
import sys
import time
from pathlib import Path

# The MongoDB driver, then this package's own modules.
from pymongo import MongoClient
from pymongo.database import Database
from pymongo.errors import AutoReconnect, ConnectionFailure, OperationFailure, PyMongoError

from grazioso import audit, counters, indexes, schema
from grazioso.config import DEFAULT_ENV_FILE, PREFIX, connect, load_env_file, load_settings
from grazioso.errors import ConfigError, GraziosoError
from grazioso.logs import configure_logging, register_secret

LOG = logging.getLogger(__name__)

# The account names this tool creates, one per job.
OWNER_USER = "grazioso_owner"
WRITER_USER = "grazioso_writer"
DASHBOARD_USER = "grazioso_dashboard"
# The single read-write account of version 2.0.0, removed by setup from 2.1.0 on.
LEGACY_APP_USER = "grazioso_app"
# MongoDB answers createUser and createRole for an existing name with these codes.
USER_EXISTS = 51003
ROLE_EXISTS = 51002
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


def write_env(path: Path, updates: dict[str, str], remove: tuple[str, ...] = ()) -> None:
    """Sets KEY='value' lines in a .env file, drops the keys in `remove`, and keeps every other line.

    Values are single-quoted, which python-dotenv reads literally, so "#" or "=" in a password is
    not taken for a comment or a second assignment. On Linux and macOS the file is made readable
    by its owner only; on Windows it inherits the user profile's permissions.
    """
    lines = path.read_text(encoding="utf-8").splitlines() if path.exists() else []
    lines = [line for line in lines if line.split("=", 1)[0].strip() not in remove]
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
    password is rotated. An existing account's role list is not replaced in one updateUser call,
    because replacing roles needs the revokeRole action on every database; instead the password
    alone is changed, missing roles are granted and extra roles revoked, each of which needs only
    the owner's rights on this database.
    """
    try:
        # The server stores only a salted SCRAM-SHA-256 hash of the password, never the password.
        db.command("createUser", user, pwd=password, roles=roles, mechanisms=["SCRAM-SHA-256"])
        return
    except OperationFailure as exc:
        if exc.code != USER_EXISTS:
            raise
    db.command("updateUser", user, pwd=password, mechanisms=["SCRAM-SHA-256"])
    # usersInfo reports the roles the account holds now, as {"role": ..., "db": ...} pairs.
    current = db.command("usersInfo", user)["users"][0]["roles"]
    wanted = {(r["role"], r["db"]) for r in roles}
    have = {(r["role"], r["db"]) for r in current}
    if wanted - have:
        db.command("grantRolesToUser", user, roles=[{"role": r, "db": d} for r, d in sorted(wanted - have)])
    if have - wanted:
        db.command(
            "revokeRolesFromUser", user, roles=[{"role": r, "db": d} for r, d in sorted(have - wanted)]
        )


def role_privileges(database: str) -> dict[str, list[dict]]:
    """Returns the three custom roles as MongoDB privilege lists, each naming one collection.

    Built-in roles such as read or readWrite cover every collection in a database, so a reader
    could also read the audit log. Custom roles name the collection and the actions, and nothing
    else: shelterReader can only find animals; shelterWriter can find and change animals, take
    the next record number from the counter, and append to the audit log, but cannot read, edit
    or delete an audit entry; auditReader, given to the owner, can only read the audit log.
    """
    # A privilege pairs a resource (one collection in one database) with the actions allowed on
    # it. An action not listed is refused by the server, whatever the program asks for.
    animals = {"db": database, "collection": "animals"}
    audit_log = {"db": database, "collection": audit.COLLECTION}
    counter = {"db": database, "collection": counters.COLLECTION}
    return {
        # The dashboard. "find" is the action behind every query, count and aggregation.
        "shelterReader": [{"resource": animals, "actions": ["find"]}],
        # The import tool and any program that edits records. "remove" is MongoDB's name for delete.
        "shelterWriter": [
            {"resource": animals, "actions": ["find", "insert", "update", "remove"]},
            # update runs the counter's $inc; insert lets upsert create the counter on first use.
            {"resource": counter, "actions": ["find", "insert", "update"]},
            # Insert only: the writer adds audit entries but can never read, edit or delete one.
            {"resource": audit_log, "actions": ["insert"]},
        ],
        # Granted to the owner, so an administrator can review the log without touching records.
        "auditReader": [{"resource": audit_log, "actions": ["find"]}],
    }


def _privilege_set(privileges: list[dict]) -> set[tuple[str, str, tuple[str, ...]]]:
    """Reduces a privilege list to comparable (database, collection, sorted actions) tuples."""
    return {
        (p["resource"].get("db", ""), p["resource"].get("collection", ""), tuple(sorted(p["actions"])))
        for p in privileges
    }


def upsert_role(db: Database, role: str, privileges: list[dict]) -> None:
    """Creates a custom role, leaves it alone if it already matches, or rebuilds it if it changed.

    updateRole would be the obvious tool, but MongoDB requires the revokeRole action on every
    database to run it, and the owner holds userAdmin on the shelter databases only. Dropping and
    recreating a changed role needs only those rights; provision() grants the roles to their
    accounts again right after, so no account is left without one.
    """
    try:
        # roles=[] means the role inherits nothing: it holds only the privileges listed.
        db.command("createRole", role, privileges=privileges, roles=[])
        return
    except OperationFailure as exc:
        if exc.code != ROLE_EXISTS:
            raise
    # showPrivileges makes the server list what the role actually allows, so it can be compared.
    current = db.command("rolesInfo", role, showPrivileges=True)["roles"][0]["privileges"]
    if _privilege_set(current) != _privilege_set(privileges):
        db.command("dropRole", role)
        db.command("createRole", role, privileges=privileges, roles=[])


def ensure_collection(db: Database, name: str, validator: dict | None = None) -> None:
    """Creates a collection, and attaches or refreshes its validator, so setup can be rerun.

    validationLevel "strict" checks every insert and update, and validationAction "error"
    rejects a document that fails instead of only logging a warning.
    """
    options = (
        {"validator": validator, "validationLevel": "strict", "validationAction": "error"}
        if validator
        else {}
    )
    if name not in db.list_collection_names():
        db.create_collection(name, **options)
    elif validator:
        # collMod changes an existing collection's options, here its validator, and keeps its data.
        db.command("collMod", name, **options)


def prepare_database(client: MongoClient, database: str) -> None:
    """Creates the collections with their validators, the indexes and the custom roles.

    Safe to rerun: each step creates what is missing and refreshes what exists. The animals
    validator (version 2.3.0, finding D7) is attached with validationLevel "strict", so it also
    checks updates to records that were saved before it existed.
    """
    db = client[database]
    ensure_collection(db, "animals", schema.animals_validator())
    ensure_collection(db, counters.COLLECTION)
    ensure_collection(db, audit.COLLECTION, audit.VALIDATOR)
    indexes.ensure_indexes(db)
    for role, privileges in role_privileges(database).items():
        upsert_role(db, role, privileges)
    # The owner account was created in the admin database, so the grant runs there and names the
    # database the role belongs to.
    client.admin.command("grantRolesToUser", OWNER_USER, roles=[{"role": "auditReader", "db": database}])


def provision(client: MongoClient, database: str) -> dict[str, tuple[str, str]]:
    """Prepares `database` and creates or rotates the application accounts; returns their logins.

    The single readWrite account of version 2.0.0 (the same access CS 340's aacuser had) is
    replaced by two accounts that can do only their own job (finding D11): the dashboard's
    account can read animals and nothing else, and the writer's can change animals and append to
    the audit log. The owner is granted auditReader so an administrator can review the log.
    """
    db = client[database]
    prepare_database(client, database)
    with contextlib.suppress(OperationFailure):  # the 2.0.0 account may not exist
        db.command("dropUser", LEGACY_APP_USER)
    accounts = {
        "writer": (WRITER_USER, generate_password()),
        "dashboard": (DASHBOARD_USER, generate_password()),
    }
    upsert_user(db, WRITER_USER, accounts["writer"][1], [{"role": "shelterWriter", "db": database}])
    upsert_user(db, DASHBOARD_USER, accounts["dashboard"][1], [{"role": "shelterReader", "db": database}])
    return accounts


def reset_data(client: MongoClient, database: str) -> None:
    """Drops the animals and counters collections and prepares them again, keeping the audit log.

    Emptying the collection is an owner's job (dropCollection comes with dbAdmin); the writer
    account cannot do it, so a bug in the import tool can never wipe the data. The audit log is
    kept, because a reset is exactly the kind of event it exists to outlive.
    """
    db = client[database]
    db.drop_collection("animals")
    db.drop_collection(counters.COLLECTION)
    prepare_database(client, database)


def teardown(client: MongoClient, database: str) -> None:
    """Removes every user, role and document from `database`; the tests use it on their scratch database."""
    db = client[database]
    # Dropping a database removes its collections but not the accounts and roles defined on it,
    # so those are dropped first.
    db.command("dropAllUsersFromDatabase")
    db.command("dropAllRolesFromDatabase")
    client.drop_database(database)


def _plain_client(host: str, port: int, timeout_ms: int = 3000) -> MongoClient:
    """Returns a client with no login, for ping and for the localhost exception."""
    # directConnection talks to this one server instead of looking for other members of a cluster.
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
    # Where the server is and which two databases the owner will manage: the shelter's and the tests'.
    host = os.environ.get(f"{PREFIX}MONGO_HOST", "127.0.0.1")
    port = int(os.environ.get(f"{PREFIX}MONGO_PORT", "27018"))
    databases = [
        os.environ.get(f"{PREFIX}DATABASE", "aac"),
        os.environ.get(f"{PREFIX}TEST_DATABASE", "aac_test"),
    ]
    # A server that already has an administrator logs in as it; a brand-new one uses the
    # localhost exception, which allows one unauthenticated connection to create the first user.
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
    # userAdmin manages accounts and roles and dbAdmin manages collections, validators and
    # indexes; neither one reads or writes animal records.
    roles = [{"role": role, "db": db} for db in databases for role in ("userAdmin", "dbAdmin")]
    # hostManager covers server-wide commands such as shutdown (for `stop`) and fsync.
    roles.append({"role": "hostManager", "db": "admin"})
    password = generate_password()
    # The only kind of role the localhost exception accepts; it is replaced right after login.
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
    # authSource names the database the account was created in, which is where it must log in.
    owner = MongoClient(
        host, port, username=OWNER_USER, password=password, authSource="admin", serverSelectionTimeoutMS=5000
    )
    with owner:
        # updateUser replaces the whole role list, so userAdminAnyDatabase is gone after this call.
        owner.admin.command("updateUser", OWNER_USER, roles=roles)
    # Save the owner's login to .env, and into this process so later steps can use it at once.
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
    # Log in as the owner, create the collections, validators, indexes and the other accounts.
    owner = load_settings("owner")
    with connect(owner) as client:
        accounts = provision(client, owner.database)
    # Each new account's user name and password become two lines in .env.
    updates = {}
    for role, (user, password) in accounts.items():
        updates[f"{PREFIX}{role.upper()}_USER"] = user
        updates[f"{PREFIX}{role.upper()}_PASSWORD"] = password
    # The 2.0.0 account was dropped by provision(), so its login is removed from .env too.
    write_env(env_file, updates, remove=(f"{PREFIX}APP_USER", f"{PREFIX}APP_PASSWORD"))
    LOG.info(
        "provisioned %s with %d account(s); logins saved to %s", owner.database, len(accounts), env_file.name
    )


def reset(env_file: Path) -> None:
    """Empties animals and counters in the shelter database with the owner account."""
    owner = load_settings("owner")
    with connect(owner) as client:
        reset_data(client, owner.database)
    LOG.info(
        "emptied animals and counters in %s; run `python -m grazioso.seed` to import again", owner.database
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
    # One positional command, plus where .env lives and how long `wait` keeps trying.
    parser = argparse.ArgumentParser(prog="python -m grazioso.admin", description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=["bootstrap", "setup", "reset", "stop", "wait"])
    parser.add_argument(
        "--env-file", type=Path, default=Path(os.environ.get(f"{PREFIX}ENV_FILE", DEFAULT_ENV_FILE))
    )
    parser.add_argument("--timeout", type=float, default=60, help="seconds `wait` keeps trying")
    # Set up logging (which hides any registered secret), then read the saved logins from .env.
    args = parser.parse_args(argv)
    configure_logging()
    load_env_file(args.env_file)
    # Run the chosen command; `wait` polls the server until it answers or the timeout passes.
    try:
        if args.command == "bootstrap":
            bootstrap(args.env_file)
        elif args.command == "setup":
            setup(args.env_file)
        elif args.command == "reset":
            reset(args.env_file)
        elif args.command == "stop":
            stop()
        else:
            wait_for_server(
                os.environ.get(f"{PREFIX}MONGO_HOST", "127.0.0.1"),
                int(os.environ.get(f"{PREFIX}MONGO_PORT", "27018")),
                args.timeout,
            )
    # Any expected failure becomes one log line and exit code 1, not a traceback.
    except (GraziosoError, ConfigError, PyMongoError) as exc:
        LOG.error("%s failed: %s", args.command, exc)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
