"""AnimalShelter: create, read, update and delete for the animals collection, with real errors.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.5.3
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
    role that writes, so even a bug here cannot make it change a record. Every filter, change
    and new record passes through the allowlist in grazioso.query before it is sent (version
    2.2.0, finding D10), because this module serves any client, and a safe dashboard does not
    make an unsafe caller safe. New records get their number from the atomic counter, and a
    record the server's validator refuses comes back as ValidationFailedError with the broken
    rules named (version 2.3.0, findings D6 and D7). Breed and outcome counts are computed by
    aggregation pipelines on the server (version 2.4.0), so only totals cross the network.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from pymongo import MongoClient
from pymongo.errors import DuplicateKeyError, ExecutionTimeout, OperationFailure, PyMongoError, WriteError

from grazioso import audit, counters
from grazioso.analytics import breed_counts_pipeline, outcome_counts_pipeline
from grazioso.config import DbSettings, connect
from grazioso.errors import (
    DataAccessError,
    DuplicateRecordError,
    InvalidRequestError,
    PermissionDeniedError,
    QueryTimeoutError,
    ValidationFailedError,
)
from grazioso.query import build_query, build_update, check_document, check_projection, check_sort
from grazioso.schema import explain_rejection

LOG = logging.getLogger(__name__)

# MongoDB error codes this module turns into friendlier exceptions.
DOCUMENT_VALIDATION_FAILURE = 121
UNAUTHORIZED = 13
AUTHENTICATION_FAILED = 18


@contextmanager
def translate_errors(action: str) -> Iterator[None]:
    """Turns driver exceptions raised inside the block into this package's exceptions.

    One translator for every method states the rule once: a taken record number is a
    DuplicateRecordError, a validator refusal is a ValidationFailedError, a timeout is a
    QueryTimeoutError, a refused role is PermissionDeniedError, and anything else from the
    driver is a DataAccessError. Each is logged with the action that failed and the server's
    details, so the log says "read records failed" and why; the exception's own message never
    carries the server's text, because callers show it to people.
    """
    try:
        yield
    except DuplicateKeyError as exc:
        LOG.warning("%s refused: duplicate key %s", action, (exc.details or {}).get("keyValue"))
        raise DuplicateRecordError("That record number is already taken.") from exc
    except WriteError as exc:
        if exc.code != DOCUMENT_VALIDATION_FAILURE:
            LOG.error("%s failed on the server: %s", action, exc)
            raise DataAccessError(f"The database could not {action}.") from exc
        reason = explain_rejection((exc.details or {}).get("errInfo"))
        LOG.warning("%s refused by the validator: %s", action, reason)
        raise ValidationFailedError(f"The database refused the record: {reason}.") from exc
    except ExecutionTimeout as exc:
        LOG.error("%s stopped by the server time limit", action)
        raise QueryTimeoutError(
            f"The request to {action} took too long and was stopped. Try a narrower filter."
        ) from exc
    except OperationFailure as exc:
        if exc.code in (UNAUTHORIZED, AUTHENTICATION_FAILED):
            LOG.warning("%s refused: the account lacks the required role (%s)", action, exc.code)
            raise PermissionDeniedError(f"This account is not allowed to {action}.") from exc
        # The server's own message can name databases, collections and query details, so it
        # goes to the log only; the exception a caller may show to a person stays generic
        # (CWE-209, found in the version 2.5.1 security review).
        LOG.error("%s failed on the server: %s", action, exc)
        raise DataAccessError(f"The database could not {action}.") from exc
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
    # CS 340's _require_dict() and _as_update_document() moved into grazioso.query, where the
    # allowlist now checks every argument in one place (see build_query and build_update).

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
        # The projection {"_id": 1, "rec_num": 1} returns only those two fields of each record, and
        # max_time_ms makes the server itself stop the lookup if it runs past the time limit.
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

    def create(self, data: dict) -> int:
        """Inserts one record and returns its record number (the C in CRUD).

        A record without a rec_num gets the next number from the atomic counter, so two writers
        saving at the same moment can never receive the same number (finding D6). The server's
        validator checks the record before it is saved (finding D7).

        Raises:
            InvalidQueryError: `data` is empty, or holds an unknown field or a wrongly typed value.
            ValidationFailedError: The server's validator refused the record; the rules are named.
            DuplicateRecordError: The record number is already taken.
            PermissionDeniedError: The account has no role that inserts.
            DataAccessError: The server failed.
        """
        document = check_document(data)
        with translate_errors("create a record"):
            if "rec_num" not in document:
                document["rec_num"] = counters.next_rec_num(self.database)
            self.collection.insert_one(document)
        self._audit("create", [document["rec_num"]], 1)
        return document["rec_num"]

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
            InvalidQueryError: The filter, projection or sort is outside the allowlist.
            InvalidRequestError: A limit outside 1 to MAX_RESULTS, or a negative skip.
            QueryTimeoutError: The query ran past the time limit.
            DataAccessError: The database failed; this is never reported as an empty list.
        """
        mongo_filter = build_query(query)
        fields = check_projection(projection)
        order = check_sort(sort)
        if not 1 <= limit <= self.MAX_RESULTS or skip < 0:
            raise InvalidRequestError(f"limit must be 1 to {self.MAX_RESULTS} and skip must be 0 or more.")
        with translate_errors("read records"):
            # find() returns a cursor; nothing is sent to the server until list() reads it below.
            cursor = self.collection.find(mongo_filter, fields, skip=skip, limit=limit)
            if order:
                cursor = cursor.sort(order)
            return list(cursor.max_time_ms(self._settings.query_timeout_ms))

    def count(self, query: dict) -> int:
        """Returns how many documents match `query`, counted on the server."""
        mongo_filter = build_query(query)
        with translate_errors("count records"):
            return self.collection.count_documents(mongo_filter, maxTimeMS=self._settings.query_timeout_ms)

    def breed_counts(self, query: dict, top: int = 10) -> dict[str, Any]:
        """Returns the `top` breeds among the records matching `query`, with the totals.

        The result is {"top": [{"breed", "animals"}, ...], "breeds": distinct breeds, "animals":
        matching records}, computed by one aggregation on the server.
        """
        if not 1 <= top <= 50:
            raise InvalidRequestError("top must be 1 to 50.")
        pipeline = breed_counts_pipeline(build_query(query), top)
        with translate_errors("count breeds"):
            # A pipeline ending in $facet always returns exactly one document.
            (result,) = self.collection.aggregate(pipeline, maxTimeMS=self._settings.query_timeout_ms)
        totals = result["totals"][0] if result["totals"] else {"breeds": 0, "animals": 0}
        return {"top": result["top"], "breeds": totals["breeds"], "animals": totals["animals"]}

    def outcome_counts(self, query: dict) -> list[dict[str, Any]]:
        """Returns [{"outcome", "animals"}, ...] for the records matching `query`, largest first."""
        pipeline = outcome_counts_pipeline(build_query(query))
        with translate_errors("count outcomes"):
            return list(self.collection.aggregate(pipeline, maxTimeMS=self._settings.query_timeout_ms))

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
        mongo_filter = build_query(query)
        changes = build_update(update_data)
        if many and not mongo_filter:
            raise InvalidRequestError("Refusing to update every document; pass a lookup to narrow it.")
        with translate_errors("update records"):
            targets = self._targets(mongo_filter, many)
            if not targets:
                return 0
            # Changing by _id touches exactly the records found above, even if another record
            # starts to match the lookup in between.
            result = self.collection.update_many({"_id": {"$in": [doc["_id"] for doc in targets]}}, changes)
        keys = [self._record_key(doc) for doc in targets]
        self._audit("update", keys, result.modified_count, lookup=mongo_filter, changes=changes)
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
        mongo_filter = build_query(query)
        if not mongo_filter:
            raise InvalidRequestError(
                "Refusing to delete on an empty query, which would remove every record."
            )
        with translate_errors("delete records"):
            targets = self._targets(mongo_filter, many)
            if not targets:
                return 0
            # By _id, as in update(): only the records found above are removed.
            result = self.collection.delete_many({"_id": {"$in": [doc["_id"] for doc in targets]}})
        keys = [self._record_key(doc) for doc in targets]
        self._audit("delete", keys, result.deleted_count, lookup=mongo_filter)
        return result.deleted_count
