"""The field catalog: every field an animal record may hold, with its type and display label.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.2.0
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    State once which fields exist and what type each one holds, so the query builder, the
    update checker and the dashboard all agree, and a field name that is not on this list can
    never reach MongoDB.

Decision:
    A plain dictionary of small frozen dataclasses instead of a schema library: it has no
    dependencies, it reads like the table in the README, and the $jsonSchema validator is
    checked against it by a test, so the two cannot drift apart. The CS 340 monthyear field is
    left out on purpose; it repeated the outcome datetime as text.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

STRING, INT, NUMBER, DATE = "string", "int", "number", "date"
PYTHON_TYPES: dict[str, tuple[type, ...]] = {
    STRING: (str,),
    INT: (int,),
    NUMBER: (int, float),
    DATE: (datetime,),
}


@dataclass(frozen=True)
class Field:
    """One field of an animal record.

    Attributes:
        kind: STRING, INT, NUMBER or DATE.
        label: The column heading shown to shelter staff.
        max_length: For strings, the longest value accepted in a query or a change.
        writable: False for fields that identify a record and must never change.
        optional: True when a record may leave the field out (an unnamed animal, for example).
    """

    kind: str
    label: str
    max_length: int = 100
    writable: bool = True
    optional: bool = False


FIELDS: dict[str, Field] = {
    "rec_num": Field(INT, "Record", writable=False),
    "animal_id": Field(STRING, "Animal ID", max_length=12, writable=False),
    "name": Field(STRING, "Name", max_length=40, optional=True),
    "animal_type": Field(STRING, "Animal Type", max_length=20),
    "breed": Field(STRING, "Breed", max_length=80),
    "color": Field(STRING, "Color", max_length=40),
    "sex_upon_outcome": Field(STRING, "Sex at Outcome", max_length=20),
    "age_upon_outcome": Field(STRING, "Age at Outcome", max_length=20),
    "age_upon_outcome_in_weeks": Field(NUMBER, "Age (weeks)"),
    "date_of_birth": Field(DATE, "Date of Birth"),
    "datetime": Field(DATE, "Outcome Date"),
    "outcome_type": Field(STRING, "Outcome Type", max_length=30, optional=True),
    "outcome_subtype": Field(STRING, "Outcome Subtype", max_length=30, optional=True),
    "location_lat": Field(NUMBER, "Latitude"),
    "location_long": Field(NUMBER, "Longitude"),
}


def accepts(kind: str, value: object) -> bool:
    """Returns True when `value` has the Python type a field of `kind` stores.

    bool is excluded from the numeric kinds on purpose: True is an int in Python, and a
    {"rec_num": true} filter is a mistake, not record number 1.
    """
    return isinstance(value, PYTHON_TYPES[kind]) and not isinstance(value, bool)
