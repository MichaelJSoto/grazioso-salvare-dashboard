"""Measures the before-and-after evidence for the database enhancement and writes docs/evidence/.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.5.3
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Back every number in the README and the narrative with a measurement that anyone can rerun:
    what each query examined before and after the indexes, what the indexes cost on writes and
    disk, how much data the aggregations and paging keep off the network, and how the CS 340
    module behaved under injection, concurrent inserts and an outage.

Decision:
    Two parts. The main part runs against the project's own server (port 27018, logins required)
    in the scratch test database, using the same admin, seed and AnimalShelter code as the
    application, and removes the database afterward. The reference part (skip it with
    --skip-reference) starts a throwaway mongod on port 27019 with MongoDB's default settings,
    loads the same data, and runs the untouched original/CRUD_Python_Module.py against it, because
    the CS 340 failures can only be shown with the CS 340 code. Timings are medians of repeated
    runs on one machine, reported in milliseconds; counts of keys and documents examined do not
    depend on the machine and are the numbers the narrative leans on.

Usage:
    python scripts/evidence.py                 # about two minutes, most of it the reference part
    python scripts/evidence.py --skip-reference
"""

from __future__ import annotations

# Standard library: timing, statistics, threads and temporary folders for the measurements.
import argparse
import importlib.util
import json
import os
import platform
import secrets
import shutil
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

# The driver, for sizes and version numbers, then the package being measured.
import bson
import pymongo
from pymongo import MongoClient

from grazioso import __version__, admin
from grazioso.app.views import table_view
from grazioso.config import DbSettings, connect, load_env_file, load_settings
from grazioso.errors import DataAccessError
from grazioso.explain import explain_find
from grazioso.indexes import INDEXES, ensure_indexes
from grazioso.repository import AnimalShelter
from grazioso.rescue import RESCUE_PROFILES, cs340_filter, rescue_filter
from grazioso.seed import DEFAULT_CSV, load_rows, seed

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "docs" / "evidence"
# The scratch database the owner may manage (the tests use it too; do not run both at once).
DATABASE = os.environ.get("GRAZIOSO_TEST_DATABASE", "aac_test")
REFERENCE_PORT = 27019
# CS 340 never had breed_tokens, so the "before" payloads leave it out rather than inflate them.
CS340_FIELDS = {"_id": 0, "breed_tokens": 0}


def median_ms(action, runs: int) -> float:
    """Runs `action` `runs` times and returns the median wall-clock time in milliseconds."""
    times = []
    for _ in range(runs):
        start = time.perf_counter()
        action()
        times.append((time.perf_counter() - start) * 1000)
    return round(statistics.median(times), 2)


def bson_bytes(documents: list[dict]) -> int:
    """Returns the size of `documents` as BSON, which is what crosses the wire from MongoDB."""
    return sum(len(bson.encode(doc)) for doc in documents)


def json_bytes(documents: list[dict]) -> int:
    """Returns the size of `documents` as JSON, which is what Dash sends to the browser."""
    return len(json.dumps(documents, default=str).encode("utf-8"))


def settings_in(database: str, user: str, password: str) -> DbSettings:
    """Builds settings for an account in `database` on the project's server."""
    base = load_settings("owner")
    return DbSettings(base.host, base.port, database, user, password, database)


def drop_secondary_indexes(owner: MongoClient) -> None:
    """Removes every index on animals except _id, which recreates the CS 340 situation."""
    collection = owner[DATABASE]["animals"]
    for name in collection.index_information():
        if name != "_id_":
            collection.drop_index(name)


def index_sizes(owner: MongoClient) -> dict[str, int]:
    """Returns each index's size in bytes from $collStats (needs the owner's dbAdmin role).

    A new index lives in memory until the storage engine's next checkpoint, so $collStats
    reports a placeholder 4,096 bytes for each. fsync forces the checkpoint first; the owner's
    hostManager role allows it.
    """
    owner.admin.command("fsync")
    # $collStats is a pipeline stage that reports the collection's storage sizes, not its records.
    (stats,) = owner[DATABASE]["animals"].aggregate([{"$collStats": {"storageStats": {}}}])
    return {name: int(size) for name, size in stats["storageStats"]["indexSizes"].items()}


def import_ms(owner: MongoClient, writer: AnimalShelter, *, with_indexes: bool, runs: int) -> float:
    """Times a full import `runs` times, emptying the collection first each time, and returns the median."""
    times = []
    for _ in range(runs):
        admin.reset_data(owner, DATABASE)
        if not with_indexes:
            drop_secondary_indexes(owner)
        start = time.perf_counter()
        seed(writer.database, DEFAULT_CSV, writer._settings.username)
        times.append((time.perf_counter() - start) * 1000)
    return round(statistics.median(times), 1)


def measure_main(runs: int) -> dict[str, Any]:
    """Runs every measurement on the project's server and returns the results."""
    owner = connect(load_settings("owner"))
    admin.teardown(owner, DATABASE)
    accounts = admin.provision(owner, DATABASE)
    writer = AnimalShelter(settings_in(DATABASE, *accounts["writer"]))
    dashboard = AnimalShelter(settings_in(DATABASE, *accounts["dashboard"]))
    try:
        report = seed(writer.database, DEFAULT_CSV, writer._settings.username)
        results: dict[str, Any] = {
            "import": {
                "rows_read": report.rows_read,
                "inserted": report.inserted,
                "rejected": [vars(item) for item in report.rejected],
            }
        }

        # Explain before: no secondary indexes, as in CS 340.
        drop_secondary_indexes(owner)
        queries: dict[str, Any] = {}
        for key, profile in RESCUE_PROFILES.items():
            old, new = cs340_filter(key), rescue_filter(key)
            queries[key] = {
                "label": profile.label,
                "cs340_regex_no_index": explain_find(dashboard.database, old),
                "tokens_no_index": explain_find(dashboard.database, new),
                "ms_cs340_regex_no_index": median_ms(lambda q=old: list(dashboard.collection.find(q)), runs),
            }
        # An index on breed does not rescue the unanchored regex: it still walks every key.
        owner[DATABASE]["animals"].create_index("breed", name="probe_breed")
        for key in RESCUE_PROFILES:
            queries[key]["cs340_regex_breed_index"] = explain_find(
                dashboard.database, {"breed": cs340_filter(key)["breed"]}
            )
        owner[DATABASE]["animals"].drop_index("probe_breed")
        # Explain after: the production indexes.
        ensure_indexes(owner[DATABASE])
        for key in RESCUE_PROFILES:
            new = rescue_filter(key)
            queries[key]["tokens_indexed"] = explain_find(dashboard.database, new)
            queries[key]["ms_tokens_indexed"] = median_ms(lambda q=new: dashboard.read(q), runs)
            queries[key]["same_animals"] = {
                d["rec_num"] for d in dashboard.collection.find(cs340_filter(key))
            } == {d["rec_num"] for d in dashboard.read(new)}
        results["queries"] = queries

        # Write cost of the indexes.
        results["write_cost"] = {
            "import_ms_no_secondary_indexes": import_ms(owner, writer, with_indexes=False, runs=7),
            "import_ms_with_indexes": import_ms(owner, writer, with_indexes=True, runs=7),
            "index_bytes": index_sizes(owner),
            "indexes": sorted(INDEXES),
        }

        # Paging: what CS 340 sent to the browser at start-up against one page now.
        # The page is exactly what the dashboard's grid receives: its row fields, formatted.
        everything = list(dashboard.collection.find({}, CS340_FIELDS))
        page = table_view(dashboard, "reset", 0, 10, [], {}).rows
        results["paging"] = {
            "cs340_startup_records": len(everything),
            "cs340_startup_json_bytes": json_bytes(everything),
            "page_records": len(page),
            "page_json_bytes": json_bytes(page),
        }

        # Aggregation: counting on the server against shipping the records to count them.
        aggregation: dict[str, Any] = {}
        for key in ["reset", *RESCUE_PROFILES]:
            # Ship every matching record and count breeds in Python, as CS 340 did, then ask the server.
            match = rescue_filter(key)
            shipped = list(dashboard.collection.find(match, CS340_FIELDS))
            counted = Counter(doc["breed"] for doc in shipped)
            server = dashboard.breed_counts(match, top=10)
            # Both ways must count the same animals, or the comparison means nothing.
            if server["animals"] != sum(counted.values()):
                raise RuntimeError(f"aggregation and client counts disagree for {key}")
            # Record the bytes each way moves and the median time of each.
            aggregation[key] = {
                "records": len(shipped),
                "client_side_bytes": bson_bytes(shipped),
                "server_side_bytes": len(bson.encode(server)),
                "ms_client_side": median_ms(
                    lambda m=match: list(dashboard.collection.find(m, CS340_FIELDS)), runs
                ),
                "ms_server_side": median_ms(lambda m=match: dashboard.breed_counts(m), runs),
            }
        results["aggregation"] = aggregation

        # Outage: how fast the new data layer reports a server that cannot be reached.
        dead = MongoClient("127.0.0.1", 1, serverSelectionTimeoutMS=dashboard._settings.server_timeout_ms)
        start = time.perf_counter()
        try:
            AnimalShelter(dashboard._settings, client=dead).read({})
            outcome = "returned"
        except DataAccessError:
            outcome = "DataAccessError"
        results["outage_new"] = {"raised": outcome, "seconds": round(time.perf_counter() - start, 2)}
        dead.close()
        results["server_version"] = owner.server_info()["version"]
    finally:
        writer.close()
        dashboard.close()
        admin.teardown(owner, DATABASE)
        owner.close()
    return results


def find_mongod() -> str:
    """Returns the newest installed mongod.exe, or mongod from PATH."""
    found = sorted(Path("C:/Program Files/MongoDB/Server").glob("*/bin/mongod.exe"), reverse=True)
    return str(found[0]) if found else (shutil.which("mongod") or "mongod")


def load_cs340_module():
    """Imports original/CRUD_Python_Module.py, unchanged, under the name cs340_crud."""
    spec = importlib.util.spec_from_file_location("cs340_crud", ROOT / "original" / "CRUD_Python_Module.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def measure_reference() -> dict[str, Any]:
    """Runs the CS 340 module against a default-settings MongoDB and records how it fails."""
    folder = Path(tempfile.mkdtemp(prefix="cs340-reference-"))
    command = [
        find_mongod(),
        "--port",
        str(REFERENCE_PORT),
        "--bind_ip",
        "127.0.0.1",
        "--dbpath",
        str(folder),
    ]
    # No config file, so MongoDB's default settings apply, server-side JavaScript included, which
    # the $where measurement needs. The data folder is a temporary one.
    server = subprocess.Popen(command, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)  # noqa: S603
    results: dict[str, Any] = {}
    try:
        plain = MongoClient("127.0.0.1", REFERENCE_PORT, serverSelectionTimeoutMS=20000)
        plain.admin.command("ping")
        records, _ = load_rows(DEFAULT_CSV)
        plain["aac"]["animals"].insert_many([record for _, record in records])
        crud = load_cs340_module()

        # Connection string (finding D9): one password per reserved character, so the result is the
        # same on every run. Each is a valid MongoDB password; only the URI building differs.
        results["uri_cs340"] = {}
        for index, char in enumerate("@:/?"):
            reserved = secrets.token_hex(8) + char + secrets.token_hex(8)
            user = f"reserved{index}"
            plain.admin.command("createUser", user, pwd=reserved, roles=[{"role": "read", "db": "aac"}])
            try:
                crud.AnimalShelter(user, reserved, "127.0.0.1", REFERENCE_PORT)
                outcome = "connected"
            except (pymongo.errors.PyMongoError, ValueError) as exc:
                outcome = f"{type(exc).__name__}: {str(exc).split('.')[0]}"
            results["uri_cs340"][char] = outcome
        # The rest of the reference part needs a password the CS 340 module can carry.
        password = secrets.token_hex(16)
        plain.admin.command("createUser", "aacuser", pwd=password, roles=[{"role": "readWrite", "db": "aac"}])

        def shelter():
            """Opens a CS 340 AnimalShelter the way the notebook did, with its login."""
            return crud.AnimalShelter("aacuser", password, "127.0.0.1", REFERENCE_PORT)

        # Injection: one $where filter through the CS 340 read().
        start = time.perf_counter()
        found = shelter().read({"$where": "sleep(1) || true"})
        results["where_injection"] = {
            "filter": '{"$where": "sleep(1) || true"}',
            "seconds": round(time.perf_counter() - start, 1),
            "records_returned": len(found),
        }

        # Race: CS 340's create() from eight threads at once.
        created: list[int] = []
        lock = threading.Lock()

        def worker(thread: int) -> None:
            """Creates 25 records through the CS 340 module and records the numbers they got."""
            mine = shelter()
            for n in range(25):
                data = {"animal_id": f"A9{thread:02d}{n:03d}", "animal_type": "Dog", "breed": "Beagle"}
                mine.create(data)
                with lock:
                    created.append(data["rec_num"])

        # Start all eight at once, wait for them, then count how many records share a number.
        threads = [threading.Thread(target=worker, args=(t,)) for t in range(8)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        counts = Counter(created)
        results["race"] = {
            "threads": 8,
            "records_created": len(created),
            "distinct_numbers": len(counts),
            "numbers_used_more_than_once": sum(1 for c in counts.values() if c > 1),
        }

        # Outage: the CS 340 read() after the server stops.
        before_outage = shelter()
        server.terminate()
        server.wait(30)
        start = time.perf_counter()
        answer = before_outage.read({"animal_type": "Dog"})
        results["outage_cs340"] = {
            "returned": f"{type(answer).__name__} of {len(answer)}",
            "seconds": round(time.perf_counter() - start, 1),
        }
    finally:
        if server.poll() is None:
            server.terminate()
            server.wait(30)
        shutil.rmtree(folder, ignore_errors=True)
    return results


def _cell(plan: dict) -> str:
    """Formats one explain result as the main stage with the keys and documents examined."""
    stage = "IXSCAN" if "IXSCAN" in plan["stages"] else "COLLSCAN"
    return f"{stage}: {plan['keys_examined']:,} keys, {plan['docs_examined']:,} docs"


def write_markdown(results: dict[str, Any]) -> str:
    """Renders the results as the tables in docs/evidence/README.md."""
    q = results["queries"]
    imp = results["import"]
    # The page opens with what was measured, on which versions and machine, then the import.
    lines = [
        "# Evidence",
        "",
        f"Measured {results['measured_at']} with `python scripts/evidence.py` "
        f"(version {results['version']}), MongoDB {results['server_version']}, "
        f"Python {results['python']}, PyMongo {results['pymongo']}, {results['machine']}. "
        f"Times are medians of {results['runs']} runs on one machine; the counts of keys and "
        "documents examined do not depend on the machine.",
        "",
        "## Import",
        "",
        f"{imp['rows_read']:,} rows read, {imp['inserted']:,} inserted, {len(imp['rejected'])} rejected:",
        "",
    ]
    # One bullet per rejected CSV row, with its line, animal id and reason.
    lines += [f"- line {r['line']} ({r['animal_id']}): {r['reason']}" for r in imp["rejected"]]
    # The rescue query table: what the server examined in each of the four set-ups.
    header = (
        "| Profile | Returned | CS 340 regex, no index | Exact parts, no index "
        "| CS 340 regex, breed index | Exact parts, rescue_filter index |"
    )
    lines += [
        "",
        "## Rescue queries: what the server examined (finding D3)",
        "",
        header,
        "|---|---|---|---|---|---|",
    ]
    for row in q.values():
        # One row per rescue profile: how many it returned, then each set-up's plan.
        cells = [
            row["label"],
            str(row["tokens_indexed"]["returned"]),
            _cell(row["cs340_regex_no_index"]),
            _cell(row["tokens_no_index"]),
            _cell(row["cs340_regex_breed_index"]),
            _cell(row["tokens_indexed"]),
        ]
        lines.append("| " + " | ".join(cells) + " |")
    # The timing table: the CS 340 query against the new one, and whether both found the same animals.
    lines += [
        "",
        "| Profile | CS 340 regex, no index (ms) | Exact parts with index (ms) | Same animals |",
        "|---|---|---|---|",
    ]
    for row in q.values():
        cells = [row["label"], str(row["ms_cs340_regex_no_index"]), str(row["ms_tokens_indexed"])]
        lines.append("| " + " | ".join([*cells, str(row["same_animals"])]) + " |")
    # What the indexes cost: slower imports and disk space, the other side of faster reads.
    w = results["write_cost"]
    sizes = ", ".join(f"{k} {v:,} bytes" for k, v in sorted(w["index_bytes"].items()))
    lines += [
        "",
        "## What the indexes cost (the trade-off)",
        "",
        f"- Import of the 10,000-row file, no secondary indexes: {w['import_ms_no_secondary_indexes']:,} ms.",
        f"- The same import with the three indexes: {w['import_ms_with_indexes']:,} ms.",
        f"- Index sizes: {sizes}.",
    ]
    # Paging: the records and bytes CS 340 sent at start-up against one page now, then the
    # aggregation table header.
    p = results["paging"]
    lines += [
        "",
        "## Paging (finding D1)",
        "",
        f"- CS 340 start-up: {p['cs340_startup_records']:,} records, "
        f"{p['cs340_startup_json_bytes']:,} bytes of JSON.",
        f"- One page now: {p['page_records']} records, {p['page_json_bytes']:,} bytes of JSON.",
        "",
        "## Breed counts: server-side aggregation against shipping the records",
        "",
        "| View | Records | Shipped to count (bytes) | Aggregation result (bytes) "
        "| Shipping (ms) | Aggregation (ms) |",
        "|---|---|---|---|---|---|",
    ]
    # One row per view: shipping every record to count in Python against counting on the server.
    for key, row in results["aggregation"].items():
        label = "All animals" if key == "reset" else q[key]["label"]
        cells = [
            label,
            f"{row['records']:,}",
            f"{row['client_side_bytes']:,}",
            f"{row['server_side_bytes']:,}",
        ]
        lines.append(
            "| " + " | ".join([*cells, str(row["ms_client_side"]), str(row["ms_server_side"])]) + " |"
        )
    # The outage: the new layer raises an error where CS 340 returned an empty list.
    new = results["outage_new"]
    lines += [
        "",
        "## Outage (finding D5)",
        "",
        f"- New data layer: {new['raised']} after {new['seconds']} s.",
    ]
    # The reference part runs only when asked for: the CS 340 module's injection, race and
    # connection-string results on a throwaway server.
    ref = results.get("reference")
    if ref:
        old, where, race = ref["outage_cs340"], ref["where_injection"], ref["race"]
        lines += [
            f"- CS 340 module: returned a {old['returned']} after {old['seconds']} s, "
            "the same empty list a filter with no matches returns.",
            "",
            "## CS 340 module on a default-settings server (reference part)",
            "",
            f"- Injection (finding D10): `{where['filter']}` through `read()` ran for "
            f"{where['seconds']} s and returned {where['records_returned']:,} records.",
            f"- Race (finding D6): {race['threads']} threads created {race['records_created']} records "
            f"with {race['distinct_numbers']} distinct numbers; "
            f"{race['numbers_used_more_than_once']} numbers were given to more than one record.",
            "- Connection string (finding D9), the CS 340 module with a password holding each reserved "
            "character:",
        ]
        lines += [f"  - `{char}`: {outcome}" for char, outcome in ref["uri_cs340"].items()]
        lines += [
            "  The new data layer logs in with all four; see tests/test_repository.py.",
        ]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    """Runs the measurements and writes evidence.json and README.md under docs/evidence/."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--skip-reference", action="store_true", help="skip the CS 340 reference part")
    parser.add_argument("--runs", type=int, default=21, help="repetitions behind each median")
    args = parser.parse_args(argv)
    load_env_file()
    results = measure_main(args.runs)
    results.update(
        measured_at=datetime.now(UTC).strftime("%Y-%m-%d"),
        version=__version__,
        python=platform.python_version(),
        pymongo=pymongo.version,
        machine=f"{platform.system()} {platform.release()}, {platform.machine()}",
        runs=args.runs,
    )
    if not args.skip_reference:
        results["reference"] = measure_reference()
    elif (OUT / "evidence.json").is_file():
        # The reference part does not depend on this project's code, so a quick rerun keeps the last one.
        previous = json.loads((OUT / "evidence.json").read_text(encoding="utf-8"))
        if "reference" in previous:
            results["reference"] = previous["reference"]
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "evidence.json").write_text(json.dumps(results, indent=2, default=str) + "\n", encoding="utf-8")
    (OUT / "README.md").write_text(write_markdown(results), encoding="utf-8")
    print(write_markdown(results))
    return 0


if __name__ == "__main__":
    sys.exit(main())
