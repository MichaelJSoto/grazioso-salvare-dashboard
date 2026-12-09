"""The insert-only audit log: who created, changed or removed which records, and when.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.5.3
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Give the shelter a record of every change to its data that the people making changes cannot
    rewrite. CS 340 kept no history: a record that was edited or deleted left no trace of who did
    it or what it looked like before.

Decision:
    A separate audit_log collection that the writer account may insert into but not read, update
    or delete, enforced by the server's role system rather than by this code. Only the owner can
    read it. Each entry stores the account, the action, the lookup that chose the records and the
    record numbers touched, cut to fixed sizes so one huge request cannot bloat the log, and the
    collection carries its own $jsonSchema validator, so a malformed entry is refused. The entry
    is written right after the change it describes; MongoDB runs here as a single server, which
    has no multi-document transactions, so a failure between the two writes is logged as an error
    and raised to the caller instead of being hidden.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

from pymongo.database import Database

LOG = logging.getLogger(__name__)

COLLECTION = "audit_log"
ACTIONS = ("create", "update", "delete")
MAX_TEXT = 500
MAX_IDS = 50

# The server refuses any audit entry that does not have this shape, whichever program writes it.
VALIDATOR = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": ["at", "actor", "action", "target", "count"],
        # No fields beyond the ones listed below, so an entry cannot smuggle in extra data.
        "additionalProperties": False,
        "properties": {
            "_id": {"bsonType": "objectId"},
            "at": {"bsonType": "date"},
            "actor": {"bsonType": "string", "minLength": 1, "maxLength": 63},
            "action": {"enum": list(ACTIONS)},
            "target": {"bsonType": "string", "maxLength": 63},
            "lookup": {"bsonType": "string", "maxLength": MAX_TEXT},
            "changes": {"bsonType": "string", "maxLength": MAX_TEXT},
            "count": {"bsonType": "int", "minimum": 0},
            # Record numbers, or the _id as text for a record that has no number.
            "ids": {"bsonType": "array", "maxItems": MAX_IDS, "items": {"bsonType": ["int", "string"]}},
        },
    }
}


def summarize(document: dict | None) -> str:
    """Renders a lookup or change document as compact JSON, cut to MAX_TEXT characters.

    default=str turns dates and ObjectIds into text, so any document can be summarized.
    """
    text = json.dumps(document or {}, default=str, sort_keys=True, separators=(",", ":"))
    return text if len(text) <= MAX_TEXT else text[: MAX_TEXT - 3] + "..."


def build_entry(
    *,
    actor: str,
    action: str,
    target: str,
    count: int,
    ids: list[Any],
    lookup: dict | None = None,
    changes: dict | None = None,
) -> dict[str, Any]:
    """Builds one audit document that fits the validator, without writing it."""
    if action not in ACTIONS:
        raise ValueError(f"Unknown audit action {action!r}.")
    entry: dict[str, Any] = {
        "at": datetime.now(UTC),
        "actor": actor,
        "action": action,
        "target": target,
        "count": int(count),
        "ids": [value if isinstance(value, int) else str(value) for value in ids[:MAX_IDS]],
    }
    if lookup is not None:
        entry["lookup"] = summarize(lookup)
    if changes is not None:
        entry["changes"] = summarize(changes)
    return entry


def record(database: Database, **fields: Any) -> None:
    """Appends one entry to the audit log. Raises the driver error if the server refuses it."""
    database[COLLECTION].insert_one(build_entry(**fields))
    LOG.info(
        "audit: %s %s %d record(s) in %s",
        fields["actor"],
        fields["action"],
        fields["count"],
        fields["target"],
    )
