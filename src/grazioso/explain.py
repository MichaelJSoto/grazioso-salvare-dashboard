"""Reads MongoDB's explain("executionStats") output for a query and keeps the numbers that matter.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.4.0
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Turn "the index makes it faster" from a claim into a measurement: how many index keys and
    documents the server examined to return how many records, and which plan it chose.

Decision:
    The explain command is run directly with verbosity "executionStats", which executes the
    winning plan and reports what it touched. The plan tree differs between MongoDB's classic and
    slot-based engines, so the stage names are collected by walking the whole tree rather than by
    reading fixed keys. Only find privileges are needed, so the read-only dashboard account can
    run it.
"""

from __future__ import annotations

from typing import Any

from pymongo.database import Database


def _stages(node: object) -> list[str]:
    """Collects every "stage" value in a plan tree, parents before children."""
    found: list[str] = []
    if isinstance(node, dict):
        if isinstance(node.get("stage"), str):
            found.append(node["stage"])
        for value in node.values():
            found += _stages(value)
    elif isinstance(node, list):
        for value in node:
            found += _stages(value)
    return found


def _index_names(node: object) -> set[str]:
    """Collects every indexName in a plan tree."""
    names: set[str] = set()
    if isinstance(node, dict):
        if isinstance(node.get("indexName"), str):
            names.add(node["indexName"])
        for value in node.values():
            names |= _index_names(value)
    elif isinstance(node, list):
        for value in node:
            names |= _index_names(value)
    return names


def explain_find(database: Database, query: dict[str, Any], collection: str = "animals") -> dict[str, Any]:
    """Runs explain on a find and returns stages, index names, keys and documents examined, and time."""
    report = database.command("explain", {"find": collection, "filter": query}, verbosity="executionStats")
    stats = report["executionStats"]
    winning = report["queryPlanner"]["winningPlan"]
    return {
        "stages": _stages(winning),
        "indexes": sorted(_index_names(winning)),
        "returned": stats["nReturned"],
        "keys_examined": stats["totalKeysExamined"],
        "docs_examined": stats["totalDocsExamined"],
        "millis": stats["executionTimeMillis"],
    }
