"""Turns the grid's column filters into an allowlisted MongoDB filter that runs on the server.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.5.3
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Keep the CS 340 filter row, which let staff narrow a rescue profile further without leaving
    the page, after paging moved to the server (finding D1). The grid no longer holds all 10,000
    records, so it sends its filters to Python, and Python must build the query.

Decision:
    The grid (AG Grid) describes its filters as a JSON filter model, one entry per column, such as
    {"breed": {"filterType": "text", "type": "contains", "filter": "Lab"}}. That model arrives from
    a web page, so it is untrusted input: each entry is checked against the grid's own columns, a
    short list of filter types per kind of column, and the column's value type, and combined
    conditions are refused (the grid offers one condition per column). The result then goes
    through grazioso.query.build_query like every other filter. "contains" becomes a Contains
    object, so the text is escaped before it is ever a pattern.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from grazioso.errors import InvalidQueryError
from grazioso.fields import DATE, FIELDS, INT, NUMBER, STRING
from grazioso.query import Contains, build_query

TEXT_TYPES = {"contains", "equals", "notEqual"}
NUMBER_TYPES = {
    "equals": "$eq",
    "notEqual": "$ne",
    "lessThan": "$lt",
    "lessThanOrEqual": "$lte",
    "greaterThan": "$gt",
    "greaterThanOrEqual": "$gte",
}
DATE_TYPES = {"equals", "lessThan", "greaterThan", "inRange"}
FILTER_TYPE = {STRING: "text", INT: "number", NUMBER: "number", DATE: "date"}
MAX_TEXT = 50


def _day(value: object, column: str) -> datetime:
    """Reads the grid's date value ("2017-09-26" or "2017-09-26 00:00:00") as midnight that day."""
    if not isinstance(value, str):
        raise InvalidQueryError(f"{FIELDS[column].label} needs a date.")
    try:
        return datetime.strptime(value[:10], "%Y-%m-%d")
    except ValueError:
        raise InvalidQueryError(f"{FIELDS[column].label} needs a date, not {value[:20]!r}.") from None


def _number(value: object, column: str) -> int | float:
    """Checks a number from the grid, which sends JSON numbers; text or booleans are refused."""
    kind = FIELDS[column].kind
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InvalidQueryError(f"{FIELDS[column].label} needs a number.")
    if kind == INT:
        if value != int(value):
            raise InvalidQueryError(f"{FIELDS[column].label} needs a whole number.")
        return int(value)
    return float(value)


def _condition(column: str, entry: object) -> object:
    """Converts one column's filter entry into a condition for that field."""
    kind = FIELDS[column].kind
    if not isinstance(entry, dict) or "conditions" in entry or "operator" in entry:
        raise InvalidQueryError(f"Use one filter condition for {FIELDS[column].label}.")
    if entry.get("filterType") != FILTER_TYPE[kind]:
        raise InvalidQueryError(f"{FIELDS[column].label} cannot use that kind of filter.")
    kind_of_filter = entry.get("type")
    if kind == STRING:
        text = entry.get("filter")
        if kind_of_filter not in TEXT_TYPES or not isinstance(text, str) or not 0 < len(text) <= MAX_TEXT:
            raise InvalidQueryError(f"{FIELDS[column].label} needs 1 to {MAX_TEXT} characters of text.")
        if kind_of_filter == "contains":
            return Contains(text)
        return {"$eq" if kind_of_filter == "equals" else "$ne": text}
    if kind == DATE:
        if kind_of_filter not in DATE_TYPES:
            raise InvalidQueryError(f"{FIELDS[column].label} cannot be filtered that way.")
        start = _day(entry.get("dateFrom"), column)
        # Dates are stored with a time of day, so "on a date" means from that midnight up to,
        # but not including, the next one.
        if kind_of_filter == "equals":
            return {"$gte": start, "$lt": start + timedelta(days=1)}
        if kind_of_filter == "lessThan":
            return {"$lt": start}
        if kind_of_filter == "greaterThan":
            return {"$gte": start + timedelta(days=1)}
        return {"$gte": start, "$lt": _day(entry.get("dateTo"), column) + timedelta(days=1)}
    if kind_of_filter == "inRange":
        return {"$gte": _number(entry.get("filter"), column), "$lte": _number(entry.get("filterTo"), column)}
    if kind_of_filter not in NUMBER_TYPES:
        raise InvalidQueryError(f"{FIELDS[column].label} cannot be filtered that way.")
    return {NUMBER_TYPES[kind_of_filter]: _number(entry.get("filter"), column)}


def parse_filter_model(model: object, columns: list[str]) -> dict[str, Any]:
    """Converts the grid's filter model into a filter on `columns`, checked by the allowlist.

    Args:
        model: The grid's filterModel, a dictionary keyed by column id; None or {} means no filters.
        columns: The column ids the grid shows; no other field may be filtered.

    Raises:
        InvalidQueryError: The model is malformed, names a column outside the grid, uses a filter
            type the column does not offer, or carries a value of the wrong type.
    """
    if not model:
        return {}
    if not isinstance(model, dict) or len(model) > len(columns):
        raise InvalidQueryError("The grid's filters could not be read.")
    result: dict[str, Any] = {}
    for column, entry in model.items():
        if column not in columns:
            raise InvalidQueryError(f"The column {str(column)[:40]!r} cannot be filtered.")
        result[column] = _condition(column, entry)
    build_query(result)  # every condition must also pass the allowlist
    return result


def combine(base: dict[str, Any], extra: dict[str, Any]) -> dict[str, Any]:
    """Joins a rescue profile's filter with the grid's filters, refusing a direct contradiction.

    Both are plain AND filters, so joining them is a key-by-key merge. Where both constrain the
    same field with different operators, the operators are merged; where the profile fixes a
    value (for example sex "Intact Male") and the grid asks for a different one, the message
    says so instead of quietly returning nothing.

    The joined filter is checked by the allowlist here but returned unbuilt, with any Contains
    left as an object: AnimalShelter builds every filter itself, and a filter built twice would
    present its own escaped $regex to the allowlist, which refuses caller-supplied patterns.
    """
    joined = dict(base)
    for field, condition in extra.items():
        current = joined.get(field)
        if current is None or current == condition:
            joined[field] = condition
        elif isinstance(current, dict) and isinstance(condition, dict) and not set(current) & set(condition):
            joined[field] = {**current, **condition}
        else:
            raise InvalidQueryError(
                f"The rescue type already sets {FIELDS[field].label}; "
                "switch to All Animals to filter it freely."
            )
    build_query(joined)
    return joined
