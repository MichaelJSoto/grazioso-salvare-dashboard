"""The $jsonSchema validator on the animals collection: the database itself refuses bad records.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.5.3
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Close finding D7. CS 340's create() accepted any dictionary, so a record with a negative age,
    no breed or text coordinates could be saved, and every program reading the data had to
    defend itself. Now the server checks every insert and update against these rules, whichever
    program sends it.

Decision:
    The validator is generated from grazioso.fields.FIELDS, so the field list, the types and the
    string limits are stated once and a test proves the two agree. Rules a catalog cannot
    express are added here: allowed values for the animal type, sex and outcome, the animal ID
    pattern, the coordinate and age ranges, and additionalProperties false, which refuses any
    field that is not on the list. A $jsonSchema rule cannot compare two fields, so the rule
    that an animal cannot leave the shelter before it was born is an $expr clause joined to the
    schema with $and; $expr is a query operator, not JavaScript, so it still works with
    javascriptEnabled false.
"""

from __future__ import annotations

from typing import Any

from grazioso.fields import DATE, FIELDS, INT, NUMBER, STRING

ANIMAL_TYPES = ["Bird", "Cat", "Dog", "Livestock", "Other"]
SEXES = ["Intact Female", "Intact Male", "Neutered Male", "Spayed Female", "Unknown"]
OUTCOME_TYPES = [
    "Adoption",
    "Died",
    "Disposal",
    "Euthanasia",
    "Missing",
    "Relocate",
    "Return to Owner",
    "Rto-Adopt",
    "Transfer",
]
# The oldest age the data set records is 1,077 weeks (about 20 years); 1,560 weeks (30 years)
# leaves room for an old parrot without letting a typo such as 10,770 through.
MAX_AGE_WEEKS = 1560

# BSON is the format MongoDB stores records in; these are its type names. "double" is a decimal
# number, and a whole number stored as "int" is accepted wherever a number is.
_BSON = {STRING: "string", INT: "int", NUMBER: ["double", "int"], DATE: "date"}
# Rules beyond type and length: minimum and maximum for numbers, pattern (a regular expression
# the whole value must match) for text, and enum for a fixed list of allowed values.
_EXTRA_RULES: dict[str, dict[str, Any]] = {
    "rec_num": {"minimum": 1},
    # "A" and exactly six digits, the shelter's own ID format.
    "animal_id": {"pattern": "^A[0-9]{6}$"},
    "animal_type": {"enum": ANIMAL_TYPES},
    "sex_upon_outcome": {"enum": SEXES},
    "outcome_type": {"enum": OUTCOME_TYPES},
    "breed": {"minLength": 1},
    "age_upon_outcome_in_weeks": {"minimum": 0, "maximum": MAX_AGE_WEEKS},
    "location_lat": {"minimum": -90, "maximum": 90},
    "location_long": {"minimum": -180, "maximum": 180},
}


def _property(name: str) -> dict[str, Any]:
    """Builds the $jsonSchema rule for one catalog field."""
    spec = FIELDS[name]
    rule: dict[str, Any] = {"bsonType": _BSON[spec.kind], "description": spec.label}
    if spec.kind == STRING:
        rule["maxLength"] = spec.max_length
    rule.update(_EXTRA_RULES.get(name, {}))
    # A list field such as breed_tokens: the rule applies to each item, and the list itself must
    # hold one to four items.
    if spec.many:
        return {
            "bsonType": "array",
            "minItems": 1,
            "maxItems": 4,
            "items": {key: value for key, value in rule.items() if key != "description"},
            "description": spec.label,
        }
    return rule


def animals_validator() -> dict[str, Any]:
    """Returns the full validator: the schema, plus the birth-before-outcome rule."""
    schema = {
        "bsonType": "object",
        # Every field that is not optional must be present.
        "required": sorted(name for name, spec in FIELDS.items() if not spec.optional),
        # Refuses any field not listed under properties, so a misspelled field cannot be saved.
        "additionalProperties": False,
        # MongoDB adds _id to every record, so it has to be listed or every record would fail.
        "properties": {"_id": {"bsonType": "objectId"}} | {name: _property(name) for name in FIELDS},
    }
    # $jsonSchema checks one field at a time. $expr can compare two fields of the same record, so
    # it carries the birth-before-outcome rule; "$date_of_birth" means that field's value.
    return {"$and": [{"$jsonSchema": schema}, {"$expr": {"$lte": ["$date_of_birth", "$datetime"]}}]}


def explain_rejection(error_info: dict | None) -> str:
    """Turns the server's errInfo for a refused document into one readable sentence.

    MongoDB reports a validation failure as a nested tree (schemaRulesNotSatisfied, then
    propertiesNotSatisfied, then the rule). This walks the tree and names each field with the
    rule it broke and the value it had, for example "age_upon_outcome_in_weeks failed minimum
    (value -7.04)". Cost is O(n) in the size of the report.
    """
    found: list[str] = []

    def walk(node: object, field: str | None) -> None:
        """Collects (field, rule, value) from every leaf of the report."""
        if isinstance(node, dict):
            field = node.get("propertyName", field)
            if "operatorName" in node and "consideredValue" in node:
                value = node["consideredValue"]
                shown = f"{value:.2f}" if isinstance(value, float) else repr(value)
                found.append(f"{field or 'record'} failed {node['operatorName']} (value {shown})")
            elif node.get("operatorName") == "additionalProperties":
                found.append(f"unexpected field(s) {node.get('additionalProperties')}")
            elif node.get("operatorName") == "required":
                found.append(f"missing field(s) {node.get('missingProperties')}")
            elif node.get("operatorName") == "$expr":
                found.append("date_of_birth is after the outcome datetime")
            for child in node.values():
                walk(child, field)
        elif isinstance(node, list):
            for child in node:
                walk(child, field)

    walk((error_info or {}).get("details"), None)
    unique = list(dict.fromkeys(found))
    return "; ".join(unique) if unique else "the record does not match the schema"
