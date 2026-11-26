"""AnimalShelter: create, read, update and delete for the animals collection, with real errors.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.1.0
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    The middleware layer between MongoDB and any Python client, rebuilt from CS 340's
    CRUD_Python_Module.py. It holds no application logic, so the dashboard, the import tool and
    a reporting script can all share the same tested database code.

Decision:
    Every failure now raises a named exception instead of printing and returning False, [] or 0
    (finding D5), because in CS 340 a stopped database and a filter that matched nothing both
    produced an empty table. The connection settings arrive as a DbSettings object read from the
    environment, never as a password argument typed into a notebook (finding D8). Update and
    delete now change one document unless the caller asks for many, the reverse of CS 340's
    default, because a mistaken lookup should cost one record, not thousands; a change that
    would touch more than MAX_RESULTS records is refused outright. Every change is written to
    the audit log with the account that made it (version 2.1.0). What an account may do is
    decided by the server's roles, not by this class: the dashboard's account simply has no
    role that writes, so even a bug here cannot make it change a record.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from pymongo import MongoClient
from pymongo.errors import ExecutionTimeout, OperationFailure, PyMongoError

from grazioso import audit
from grazioso.config import DbSettings, connect
from grazioso.errors import DataAccessError, InvalidRequestError, PermissionDeniedError, QueryTimeoutError

LOG = logging.getLogger(__name__)

# MongoDB error codes this module turns into friendlier exceptions.
UNAUTHORIZED = 13
AUTHENTICATION_FAILED = 18


@contextmanager
def translate_errors(action: str) -> Iterator[None]:
    """Turns driver exceptions raised inside the block into this package's exceptions.

    One translator for every method states the rule once: a timeout is a QueryTimeoutError, a
    refused role is PermissionDeniedError, and anything else from the driver is a
    DataAccessError. Each is logged with the action that failed, so the log says "read records
    failed", not only "error".
    """
    try:
        yield
    except ExecutionTimeout as exc:
        LOG.error("%s stopped by the server time limit", action)
        raise QueryTimeoutError(
            f"The request to {action} took too long and was stopped. Try a narrower filter."
        ) from exc
    except OperationFailure as exc:
        if exc.code in (UNAUTHORIZED, AUTHENTICATION_FAILED):
            LOG.warning("%s refused: the account lacks the required role (%s)", action, exc.code)
            raise PermissionDeniedError(f"This account is not allowed to {action}.") from exc
        LOG.error("%s failed on the server: %s", action, exc)
        raise DataAccessError(f"The database could not {action}: {exc.details or exc}") from exc
    except PyMongoError as exc:
        LOG.error("%s failed: database unavailable (%s)", action, exc)
        raise DataAccessError("The database is unavailable. Try again in a minute.") from exc


class AnimalShelter:
    """CRUD operations for the animals collection in MongoDB."""

    DEFAULT_COLLECTION = "animals"
    # The most documents one read may return, and the most one update or delete may touch. The
    # dashboard asks for one page at a time; a report that needs more should page through.
    MAX_RESULTS = 1000

    def __init__(
        self,
        settings: DbSettings,
        *,
        collection: str = DEFAULT_COLLECTION,
        client: MongoClient | None = None,
    ) -> None:
        """Opens an authenticated connection, or reuses `client` when the caller already has one.

        Raises:
            PermissionDeniedError: The server refused the account.
            DataAccessError: The server could not be reached.
        """
        self._settings = settings
        self._owns_client = client is None
        self.client = client if client is not None else connect(settings)
        self.database = self.client[settings.database]
        self.collection = self.database[collection]

    def __repr__(self) -> str:
        """Names the database, collection and account, and deliberately never the password."""
        return (
            f"AnimalShelter(database={self.database.name!r}, collection={self.collection.name!r}, "
            f"user={self._settings.username!r})"
        )

    def close(self) -> None:
        """Closes the connection if this object opened it."""
        if self._owns_client:
            self.client.close()

    def __enter__(self) -> AnimalShelter:
        """Lets a caller write `with AnimalShelter(settings) as shelter:` so the client always closes."""
        return self

    def __exit__(self, *exc_info: object) -> None:
        """Closes the connection when the with block ends, even after an exception."""
        self.close()

    # ---- Private helpers -------------------------------------------
    # The first two are kept from CS 340: they examine their arguments only and never touch the
    # connection, so they can be tested without a live database.

    @staticmethod
    def _require_dict(value: object, name: str, missing_message: str) -> None:
        """Rejects an argument that is not a usable dictionary.

        All four CRUD methods take a dictionary and all four reject the same two bad inputs.
        Checking in one place means the rule is stated once, and a caller sees the same wording
        whichever method it calls. The exception is now raised to the caller instead of being
        printed and swallowed.
        """
        if value is None:
            raise InvalidRequestError(missing_message)
        if not isinstance(value, dict):
            raise InvalidRequestError(
                f"The {name} parameter must be a dictionary, not {type(value).__name__}."
            )

    @staticmethod
    def _as_update_document(update_data: dict) -> dict:
        """Returns update_data in the form the update API expects.

        MongoDB builds a change out of update operators such as $set. Handing it bare field names
        raises "update only works with $ operators", and wrapping a document that already uses
        operators inside another $set raises as well, so the two cases are told apart: plain
        fields are wrapped in $set and an operator document passes through.
        """
        operators = [key for key in update_data if key.startswith("$")]
        if not operators:
            return {"$set": update_data}
        if len(operators) != len(update_data):
            raise InvalidRequestError(
                "The update mixes $ operators with plain field names, which MongoDB rejects. "
                "Use one form or the other."
            )
        return update_data

    @staticmethod
    def _record_key(document: dict) -> int | str:
        """Returns the number staff know a record by (rec_num), or its _id when it has none."""
        rec_num = document.get("rec_num")
        return rec_num if isinstance(rec_num, int) else str(document["_id"])

    def _targets(self, query: dict, many: bool) -> list[dict]:
        """Finds the _id and rec_num of each document a change will touch, before changing them.

        Knowing the exact documents first is what lets the audit entry name them. Asking for one
        more than MAX_RESULTS reveals an oversized change without counting the whole collection.
        """
        limit = self.MAX_RESULTS + 1 if many else 1
        found = list(
            self.collection.find(query, {"_id": 1, "rec_num": 1}, limit=limit).max_time_ms(
                self._settings.query_timeout_ms
            )
        )
        if len(found) > self.MAX_RESULTS:
            raise InvalidRequestError(
                f"This change would touch more than {self.MAX_RESULTS:,} records; narrow the lookup."
            )
        return found

    def _audit(self, action: str, keys: list, count: int, **details: Any) -> None:
        """Writes the audit entry for a change that has already succeeded.

        If the server refuses the entry, the change is already saved, so the error says exactly
        that instead of pretending nothing happened.
        """
        try:
            audit.record(
                self.database,
                actor=self._settings.username,
                action=action,
                target=self.collection.name,
                count=count,
                ids=keys,
                **details,
            )
        except PyMongoError as exc:
            LOG.critical("%s of %d record(s) saved but NOT audited: %s", action, count, exc)
            raise DataAccessError(
                f"The {action} was saved, but its audit entry could not be written. Tell the administrator."
            ) from exc

    # ---- CRUD ------------------------------------------------------

    def create(self, data: dict) -> str:
        """Inserts one document and returns its new _id as a string (the C in CRUD).

        Raises:
            InvalidRequestError: `data` is missing, empty or not a dictionary.
            PermissionDeniedError: The account has no role that inserts.
            DataAccessError: The server failed or refused the insert.
        """
        self._require_dict(data, "data", "Nothing to save, because the data parameter is empty.")
        if not data:
            raise InvalidRequestError("Nothing to save, because the data parameter is empty.")
        document = dict(data)
        with translate_errors("create a record"):
            result = self.collection.insert_one(document)
        self._audit("create", [self._record_key(document)], 1)
        return str(result.inserted_id)

    def read(
        self,
        query: dict,
        projection: dict | None = None,
        *,
        sort: list[tuple[str, int]] | None = None,
        skip: int = 0,
        limit: int = MAX_RESULTS,
    ) -> list[dict[str, Any]]:
        """Returns the documents matching `query`, at most `limit` of them (the R in CRUD).

        The server applies the projection, the sort, the skip and the limit, so only the
        requested page of the requested fields crosses the network. maxTimeMS makes the server
        itself stop a query that runs too long.

        Raises:
            InvalidRequestError: A bad argument, such as a limit outside 1 to MAX_RESULTS.
            QueryTimeoutError: The query ran past the time limit.
            DataAccessError: The database failed; this is never reported as an empty list.
        """
        self._require_dict(query, "query", "A query dictionary is required; pass {} for all.")
        if projection is not None:
            self._require_dict(projection, "projection", "Pass None for whole documents.")
        if not 1 <= limit <= self.MAX_RESULTS or skip < 0:
            raise InvalidRequestError(f"limit must be 1 to {self.MAX_RESULTS} and skip must be 0 or more.")
        with translate_errors("read records"):
            cursor = self.collection.find(query, projection, skip=skip, limit=limit)
            if sort:
                cursor = cursor.sort(sort)
            return list(cursor.max_time_ms(self._settings.query_timeout_ms))

    def count(self, query: dict) -> int:
        """Returns how many documents match `query`, counted on the server."""
        self._require_dict(query, "query", "A query dictionary is required; pass {} for all.")
        with translate_errors("count records"):
            return self.collection.count_documents(query, maxTimeMS=self._settings.query_timeout_ms)

    def update(self, query: dict, update_data: dict, *, many: bool = False) -> int:
        """Changes matching documents and returns how many were modified (the U in CRUD).

        modified_count, not matched_count: a document that already holds the new value counts as
        matched and not modified, and the caller asked how many were changed. The documents are
        found first and then changed by _id, so the audit entry lists exactly the records the
        update was applied to.

        Raises:
            InvalidRequestError: The query or the changes are missing, empty, malformed, or would
                touch more than MAX_RESULTS records.
            PermissionDeniedError: The account has no role that updates.
            DataAccessError: The server failed or refused the update.
        """
        self._require_dict(query, "query", "A query dictionary is required to say what to change.")
        self._require_dict(update_data, "update_data", "A dictionary of changes is required.")
        if not update_data:
            raise InvalidRequestError("The update is empty, so there is nothing to change.")
        if many and not query:
            raise InvalidRequestError("Refusing to update every document; pass a lookup to narrow it.")
        changes = self._as_update_document(update_data)
        with translate_errors("update records"):
            targets = self._targets(query, many)
            if not targets:
                return 0
            result = self.collection.update_many({"_id": {"$in": [doc["_id"] for doc in targets]}}, changes)
        keys = [self._record_key(doc) for doc in targets]
        self._audit("update", keys, result.modified_count, lookup=query, changes=changes)
        return result.modified_count

    def delete(self, query: dict, *, many: bool = False) -> int:
        """Removes matching documents and returns how many were removed (the D in CRUD).

        An empty query is refused, as in CS 340: read() treats {} as "match everything", which is
        harmless there, but the same shorthand in a delete would empty the collection in one call.

        Raises:
            InvalidRequestError: The query is missing or empty, or would remove more than
                MAX_RESULTS records.
            PermissionDeniedError: The account has no role that deletes.
            DataAccessError: The server failed or refused the delete.
        """
        self._require_dict(query, "query", "A query dictionary is required to say what to remove.")
        if not query:
            raise InvalidRequestError(
                "Refusing to delete on an empty query, which would remove every record."
            )
        with translate_errors("delete records"):
            targets = self._targets(query, many)
            if not targets:
                return 0
            result = self.collection.delete_many({"_id": {"$in": [doc["_id"] for doc in targets]}})
        keys = [self._record_key(doc) for doc in targets]
        self._audit("delete", keys, result.deleted_count, lookup=query)
        return result.deleted_count
