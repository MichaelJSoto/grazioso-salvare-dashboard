"""Injection tests against the real server: the builder stops the payload, and the server would too (D10).

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.3.0
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Prove both walls. The first is AnimalShelter: an injected $where raises InvalidQueryError and
    nothing is sent. The second is the server: even a client that skips this package, using the
    raw driver with a valid login, gets a refusal, because the server runs with JavaScript off.

Decision:
    The raw-driver test logs in as the read-only dashboard account, the account an attacker who
    stole the dashboard's .env would have, and times the refusal. On a default MongoDB 9.0.2
    server the same filter held the server for 15.7 seconds before this change.
"""

from __future__ import annotations

import time

import pytest
from pymongo.errors import OperationFailure

from grazioso.errors import InvalidQueryError

from .conftest import animal

pytestmark = pytest.mark.mongo

SLEEPER = {"$where": "sleep(5000) || true"}
FUNCTION = {"$expr": {"$function": {"body": "function(){ return true; }", "args": [], "lang": "js"}}}


def test_shelter_refuses_the_payload_before_sending_it(dashboard_shelter, writer_shelter):
    """read(), count(), update() and delete() all refuse $where without contacting the server."""
    writer_shelter.create(animal(rec_num=1, animal_id="A700001", breed="Beagle"))
    for call in (
        lambda: dashboard_shelter.read(SLEEPER),
        lambda: dashboard_shelter.count(SLEEPER),
        lambda: writer_shelter.update(SLEEPER, {"name": "x"}),
        lambda: writer_shelter.delete(SLEEPER),
    ):
        start = time.perf_counter()
        with pytest.raises(InvalidQueryError):
            call()
        assert time.perf_counter() - start < 0.5


@pytest.mark.parametrize("payload", [SLEEPER, FUNCTION], ids=["$where", "$function"])
def test_server_refuses_javascript_even_from_the_raw_driver(dashboard_shelter, writer_shelter, payload):
    """With javascriptEnabled false, the server refuses $where and $function in well under a second."""
    writer_shelter.create(animal(rec_num=2, animal_id="A700002", breed="Beagle"))
    raw = dashboard_shelter.collection
    start = time.perf_counter()
    with pytest.raises(OperationFailure) as refused:
        raw.find_one(payload)
    assert time.perf_counter() - start < 1
    assert "javascript" in str(refused.value).lower() or "script" in str(refused.value).lower()
