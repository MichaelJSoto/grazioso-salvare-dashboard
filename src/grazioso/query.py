"""The allowlist query builder: only known fields, known operators and correctly typed values.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.5.3
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Close finding D10. CS 340's read() passed any dictionary straight to find(), so a filter such
    as {"$where": "sleep(5000) || true"} ran JavaScript on the database server. On MongoDB 9.0.2
    with default settings, that one filter held the server for 15.7 seconds in a test before this
    change. Every filter, projection, sort and change now passes through this module first.

Decision:
    An allowlist, not a blocklist. A blocklist of $where and $function would miss the next
    operator someone finds, and OWASP's guidance is to define what is accepted and reject the
    rest. So a filter may name only fields in grazioso.fields.FIELDS, use only the comparison
    operators in OPERATORS, and pass only values of each field's type, with sizes capped. That
    rules out $where, $function, $expr, $regex, $or and every operator added in future versions
    in one rule. Text search is still possible through the Contains class: code, never the
    request, turns its plain text into an escaped pattern, so a user can search for "Lab" but
    can never send a regular expression of their own.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from grazioso.errors import InvalidQueryError
from grazioso.fields import FIELDS, STRING, accepts, breed_tokens

# Comparison operators only: equal, not equal, one of a list, and the four range checks.
# Anything that runs code ($where, $function), evaluates an expression ($expr) or joins clauses
# ($or) is left off, so it is refused.
OPERATORS = frozenset({"$eq", "$ne", "$in", "$gt", "$gte", "$lt", "$lte"})
# Size caps, so one request cannot build a query big enough to slow the server down.
MAX_CONDITIONS = 12
MAX_LIST = 50
MAX_CONTAINS = 50


@dataclass(frozen=True)
class Contains:
    """A case-insensitive "text contains" condition on a string field, built only by code.

    It is a Python object, so it cannot arrive in a JSON request: an attacker can send a
    dictionary but not a Contains. re.escape() turns every regular expression character into a
    literal, so the pattern matches the text and nothing else, and the length cap keeps the scan
    short.
    """

    text: str

    def to_mongo(self) -> dict[str, str]:
        """Returns the $regex condition for the escaped text."""
        # "i" makes the match ignore upper and lower case; the pattern itself is only escaped text.
        return {"$regex": re.escape(self.text), "$options": "i"}


def _field(name: object) -> str:
    """Returns `name` if it is a known field, or raises InvalidQueryError naming the problem."""
    # No field name starts with "$", so a top-level operator such as $where or $or stops here.
    if not isinstance(name, str) or name not in FIELDS:
        shown = name if isinstance(name, str) and len(name) <= 40 else type(name).__name__
        raise InvalidQueryError(f"Unknown field {shown!r}; filters may use only the documented fields.")
    return name


def _value(name: str, value: object) -> object:
    """Checks one comparison value against the field's type and size limit."""
    spec = FIELDS[name]
    if not accepts(spec.kind, value):
        raise InvalidQueryError(f"{name} expects a {spec.kind} value, not {type(value).__name__}.")
    if spec.kind == STRING and len(value) > spec.max_length:  # type: ignore[arg-type]
        raise InvalidQueryError(f"{name} values are limited to {spec.max_length} characters.")
    return value


def _condition(name: str, condition: object) -> object:
    """Checks the right-hand side of one filter entry: a plain value, a Contains or an operator document."""
    if isinstance(condition, Contains):
        if FIELDS[name].kind != STRING or not condition.text or len(condition.text) > MAX_CONTAINS:
            raise InvalidQueryError(f"Text search on {name} needs 1 to {MAX_CONTAINS} characters of text.")
        return condition.to_mongo()
    # A plain value means "equals", as in {"sex_upon_outcome": "Intact Male"}.
    if not isinstance(condition, dict):
        return _value(name, condition)
    if not condition:
        raise InvalidQueryError(f"The condition on {name} is empty.")
    checked: dict[str, object] = {}
    # An operator document, such as {"$gte": 26, "$lte": 156}: each operator must be on the
    # list and each operand must have the field's type.
    for operator, operand in condition.items():
        if operator not in OPERATORS:
            shown = operator if isinstance(operator, str) and len(operator) <= 20 else "that operator"
            raise InvalidQueryError(f"Operator {shown!r} is not allowed; use one of {sorted(OPERATORS)}.")
        if operator == "$in":
            if not isinstance(operand, list) or not 1 <= len(operand) <= MAX_LIST:
                raise InvalidQueryError(f"$in on {name} needs a list of 1 to {MAX_LIST} values.")
            checked[operator] = [_value(name, item) for item in operand]
        else:
            checked[operator] = _value(name, operand)
    return checked


def build_query(filters: object) -> dict[str, object]:
    """Returns a MongoDB filter built only from allowed fields, operators and typed values.

    Every key is checked against the field catalog, so a top-level operator such as $where, $expr
    or $or is refused as an unknown field. Cost is O(k) in the number of conditions, capped at
    MAX_CONDITIONS.

    Raises:
        InvalidQueryError: Anything outside the allowlist, with a message that names it.
    """
    if not isinstance(filters, dict):
        raise InvalidQueryError(f"Filters must be a dictionary, not {type(filters).__name__}.")
    if len(filters) > MAX_CONDITIONS:
        raise InvalidQueryError(f"A filter may hold at most {MAX_CONDITIONS} conditions.")
    # The filter is rebuilt from checked parts, so nothing from the caller reaches MongoDB unread.
    return {_field(name): _condition(name, condition) for name, condition in filters.items()}


def check_projection(projection: object) -> dict[str, int] | None:
    """Accepts None or a dictionary of known fields (and _id) set to 0 or 1."""
    if projection is None:
        return None
    if not isinstance(projection, dict) or not projection:
        raise InvalidQueryError("A projection must be a non-empty dictionary, or None for whole records.")
    checked = {}
    for name, flag in projection.items():
        # _id is MongoDB's own key on every record, so it may be named here to leave it out.
        if name != "_id":
            _field(name)
        # 1 includes the field in the results and 0 leaves it out.
        if flag not in (0, 1) or isinstance(flag, float):
            raise InvalidQueryError(f"Projection values must be 0 or 1, not {flag!r}.")
        checked[name] = int(flag)
    return checked


def check_sort(sort: object) -> list[tuple[str, int]] | None:
    """Accepts None or a list of (known field, 1 or -1) pairs, at most three."""
    if sort is None:
        return None
    if not isinstance(sort, list) or not 1 <= len(sort) <= 3:
        raise InvalidQueryError("Sort must be a list of one to three (field, direction) pairs.")
    checked = []
    for item in sort:
        # 1 sorts from low to high and -1 from high to low.
        if not isinstance(item, (tuple, list)) or len(item) != 2 or item[1] not in (1, -1):
            raise InvalidQueryError("Each sort entry must be (field, 1) or (field, -1).")
        checked.append((_field(item[0]), int(item[1])))
    return checked


def build_update(changes: object) -> dict[str, dict[str, Any]]:
    """Returns an update document that may only $set writable fields to typed values or $unset optional ones.

    MongoDB builds a change out of update operators. A dictionary of plain fields is wrapped in
    $set, as CS 340's _as_update_document() did, so the common call stays short. An operator
    document may use only $set and $unset; $inc, $rename, $push and the rest are refused, and so
    is a mix of the two forms, which MongoDB itself rejects. rec_num and animal_id identify a
    record and can never change.
    """
    if not isinstance(changes, dict) or not changes:
        raise InvalidQueryError("A change must be a non-empty dictionary.")
    operators = [key for key in changes if isinstance(key, str) and key.startswith("$")]
    # $set writes the listed fields and leaves every other field of the record as it was.
    if not operators:
        changes = {"$set": changes}
    elif len(operators) != len(changes):
        raise InvalidQueryError("The change mixes $ operators with plain field names; use one form.")
    update: dict[str, dict[str, Any]] = {}
    for operator, fields in changes.items():
        if operator not in ("$set", "$unset") or not isinstance(fields, dict) or not fields:
            raise InvalidQueryError("Changes may only $set or $unset fields.")
        for name, value in fields.items():
            spec = FIELDS[_field(name)]
            if not spec.writable:
                raise InvalidQueryError(f"{name} identifies the record and cannot be changed.")
            if operator == "$unset" and not spec.optional:
                raise InvalidQueryError(f"{name} is required and cannot be removed.")
            # $unset removes the field and ignores the value it is given; "" is the usual filler.
            update.setdefault(operator, {})[name] = "" if operator == "$unset" else _value(name, value)
    # A new breed means new breed parts; deriving them here keeps the indexed field in step.
    if "breed" in update.get("$set", {}):
        update["$set"]["breed_tokens"] = breed_tokens(update["$set"]["breed"])
    return update


def check_document(document: object) -> dict[str, Any]:
    """Checks a new record: every key a known field, every value of that field's type.

    breed_tokens is derived from breed here rather than accepted from the caller, so the indexed
    field always agrees with the breed it came from.
    """
    if not isinstance(document, dict) or not document:
        raise InvalidQueryError("A new record must be a non-empty dictionary.")
    checked: dict[str, Any] = {}
    for name, value in document.items():
        if _field(name) == "breed_tokens":
            raise InvalidQueryError("breed_tokens is derived from breed and cannot be set directly.")
        checked[name] = _value(name, value)
    if "breed" in checked:
        checked["breed_tokens"] = breed_tokens(checked["breed"])
    return checked
