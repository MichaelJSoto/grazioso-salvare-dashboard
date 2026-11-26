"""The exceptions the data layer raises instead of printing and returning False or [].

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.3.0
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Give every kind of failure its own name, so a caller can tell "the database is down" from
    "nothing matched" from "you sent a bad request" (finding D5). In CS 340, all three came back
    as an empty list, and the dashboard showed the same empty table for each of them.

Decision:
    A small hierarchy under one base class. DataAccessError covers everything that is the
    server's fault or the network's, with QueryTimeoutError and PermissionDeniedError as narrower
    cases a caller may want to word differently. InvalidRequestError also subclasses ValueError,
    so code that already catches ValueError for bad arguments keeps working.
"""


class GraziosoError(Exception):
    """Base class for every error this package raises on purpose."""


class ConfigError(GraziosoError):
    """A required setting is missing or malformed, so the program cannot start safely."""


class InvalidRequestError(GraziosoError, ValueError):
    """The caller passed an argument the data layer refuses, before anything reaches MongoDB."""


class InvalidQueryError(InvalidRequestError):
    """A filter, projection, sort or change used a field, operator or value the allowlist refuses.

    Raised before the request leaves Python, so an injected $where never reaches the server.
    """


class ValidationFailedError(InvalidRequestError):
    """The server's $jsonSchema validator refused a record; the message names each broken rule."""


class DuplicateRecordError(InvalidRequestError):
    """The record number is already taken, so the unique index refused the insert."""


class DataAccessError(GraziosoError):
    """MongoDB could not be reached or failed while running a request.

    The dashboard shows "Database unavailable" for this error, never "No animals match".
    """


class QueryTimeoutError(DataAccessError):
    """A query ran past its time limit and the server stopped it."""


class PermissionDeniedError(DataAccessError):
    """The server refused the login, or the account lacks the role the request needs."""
