"""Tests for the $jsonSchema validator: the server refuses bad records whoever sends them (D7).

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.5.3
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Prove that each rule named in the plan (required fields, types, a non-negative age, valid
    coordinates, known values) is enforced by MongoDB itself, and that the reason comes back in
    words a person can act on.

Decision:
    The bad records are inserted with the raw driver as the writer account, skipping every Python
    check in this package, because the point of a server-side validator is that it holds even
    when the client is careless or hostile.
"""

from __future__ import annotations

from datetime import datetime

import pytest
from pymongo.errors import WriteError

from grazioso.errors import ValidationFailedError
from grazioso.fields import FIELDS
from grazioso.schema import animals_validator, explain_rejection

from .conftest import animal, raw_animal

BAD_RECORDS = {
    "negative age": ({"age_upon_outcome_in_weeks": -7.04}, "age_upon_outcome_in_weeks failed minimum"),
    "age far past any animal's life": ({"age_upon_outcome_in_weeks": 10770.0}, "failed maximum"),
    "latitude as text": ({"location_lat": "30.5 N"}, "location_lat failed bsonType"),
    "latitude off the globe": ({"location_lat": 130.0}, "location_lat failed maximum"),
    "unknown animal type": ({"animal_type": "Dragon"}, "animal_type failed enum"),
    "malformed animal ID": ({"animal_id": "A12"}, "animal_id failed pattern"),
    "date as text": ({"datetime": "2017-01-01"}, "datetime failed bsonType"),
    "born after the outcome": ({"date_of_birth": datetime(2018, 1, 1)}, "date_of_birth is after the outcome"),
}


def test_validator_covers_every_catalog_field():
    """The schema's properties are the catalog plus _id, and every non-optional field is required."""
    schema = animals_validator()["$and"][0]["$jsonSchema"]
    assert set(schema["properties"]) == set(FIELDS) | {"_id"}
    assert set(schema["required"]) == {name for name, spec in FIELDS.items() if not spec.optional}
    assert schema["additionalProperties"] is False


def test_rejection_report_is_readable():
    """A nested errInfo tree becomes one sentence naming the field, the rule and the value."""
    # The shape MongoDB returns when a latitude of 130 breaks the schema's maximum of 90.
    info = {
        "details": {
            "operatorName": "$jsonSchema",
            "schemaRulesNotSatisfied": [
                {
                    "operatorName": "properties",
                    "propertiesNotSatisfied": [
                        {
                            "propertyName": "location_lat",
                            "details": [
                                {
                                    "operatorName": "maximum",
                                    "specifiedAs": {"maximum": 90},
                                    "consideredValue": 130.0,
                                }
                            ],
                        }
                    ],
                }
            ],
        }
    }
    # All of that becomes one line, and a missing errInfo still gets a plain sentence.
    assert explain_rejection(info) == "location_lat failed maximum (value 130.00)"
    assert explain_rejection(None) == "the record does not match the schema"


@pytest.mark.mongo
def test_valid_record_is_accepted(writer_shelter):
    """The sample record passes every rule, so each failure below is caused by its one change."""
    writer_shelter.collection.insert_one(raw_animal(1))
    assert writer_shelter.count({}) == 1


@pytest.mark.mongo
@pytest.mark.parametrize(("change", "reason"), BAD_RECORDS.values(), ids=BAD_RECORDS.keys())
def test_server_refuses_each_bad_record(writer_shelter, change, reason):
    """A raw insert that breaks one rule fails with code 121, and the report names the rule."""
    with pytest.raises(WriteError) as refused:
        writer_shelter.collection.insert_one(raw_animal(2, **change))
    assert refused.value.code == 121
    assert reason in explain_rejection(refused.value.details["errInfo"])


@pytest.mark.mongo
def test_missing_and_extra_fields_are_refused(writer_shelter):
    """A record without a breed, or with a field outside the schema, is refused."""
    no_breed = raw_animal(3)
    del no_breed["breed"]
    extra = raw_animal(4, is_adoptable=True)
    for record, reason in (
        (no_breed, "missing field(s) ['breed']"),
        (extra, "unexpected field(s) ['is_adoptable']"),
    ):
        with pytest.raises(WriteError) as refused:
            writer_shelter.collection.insert_one(record)
        assert reason in explain_rejection(refused.value.details["errInfo"])


@pytest.mark.mongo
def test_shelter_reports_validator_refusals_by_name(writer_shelter):
    """Through AnimalShelter the same refusal is a ValidationFailedError with the reason in it."""
    with pytest.raises(ValidationFailedError, match="age_upon_outcome_in_weeks failed minimum"):
        writer_shelter.create(animal(age_upon_outcome_in_weeks=-1.0))


@pytest.mark.mongo
def test_updates_are_validated_too(writer_shelter):
    """validationLevel strict checks changes, so an update cannot sneak in a bad value."""
    rec_num = writer_shelter.create(animal())
    with pytest.raises(ValidationFailedError, match="location_long failed minimum"):
        writer_shelter.update({"rec_num": rec_num}, {"location_long": -500.0})
