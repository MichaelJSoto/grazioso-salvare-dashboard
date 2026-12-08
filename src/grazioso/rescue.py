"""Grazioso Salvare's rescue profiles and the indexed queries that find each profile's candidates.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.5.3
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Keep the client's rules (which breeds, which sex, what age range for each kind of rescue) as
    data in one place, and turn each profile into a query MongoDB can answer from an index.

Decision:
    The profiles are carried over from the CS 340 notebook unchanged, including its notes on the
    shelter's abbreviated breed names. What changed is how a breed is matched. CS 340 joined the
    breed names into one unanchored, case-insensitive $regex so it would also find mixes and
    crosses such as "German Shepherd Mix", and a comment claimed it ran on "the indexed breed
    field", though no index existed (finding D3). An unanchored regex has to test every key even
    when an index exists. The breed_tokens field (version 2.3.0) stores the parts of each breed,
    so an exact $in on the parts finds the purebred, the mix and the cross through a multikey
    index. tests/test_rescue.py proves the two queries return the same animals for every profile.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class RescueProfile:
    """One rescue type from the Dashboard Specifications Document."""

    label: str
    breeds: tuple[str, ...]
    sex: str
    min_weeks: float
    max_weeks: float


# The Rescue Type and Preferred Dog Breeds table, written as data rather than as three
# near-identical query functions, so the filter buttons, the queries and the chart titles all
# read from the same definition and cannot drift apart.
RESCUE_PROFILES: dict[str, RescueProfile] = {
    "water": RescueProfile(
        label="Water Rescue",
        # The specification names the Chesapeake Bay Retriever, but the Austin Animal Center
        # records that breed as "Chesa Bay Retr". Both spellings are listed so the profile
        # survives either.
        breeds=("Labrador Retriever", "Chesa Bay Retr", "Chesapeake Bay Retriever", "Newfoundland"),
        sex="Intact Female",
        min_weeks=26.0,
        max_weeks=156.0,
    ),
    "mountain": RescueProfile(
        label="Mountain or Wilderness Rescue",
        breeds=(
            "German Shepherd",
            "Alaskan Malamute",
            "Old English Sheepdog",
            "Siberian Husky",
            "Rottweiler",
        ),
        sex="Intact Male",
        min_weeks=26.0,
        max_weeks=156.0,
    ),
    "disaster": RescueProfile(
        label="Disaster or Individual Tracking",
        # The specification names the Doberman Pinscher; the data set abbreviates it to
        # "Doberman Pinsch". Both are listed for the same reason as the Chesapeake above.
        breeds=(
            "Doberman Pinsch",
            "Doberman Pinscher",
            "German Shepherd",
            "Golden Retriever",
            "Bloodhound",
            "Rottweiler",
        ),
        sex="Intact Male",
        min_weeks=20.0,
        max_weeks=300.0,
    ),
}
RESET = "reset"
UNFILTERED_LABEL = "All Animals"


def profile_label(key: str) -> str:
    """Returns the display name for a profile key, or the unfiltered wording for anything else."""
    profile = RESCUE_PROFILES.get(key)
    return profile.label if profile else UNFILTERED_LABEL


def rescue_filter(key: str) -> dict[str, Any]:
    """Turns a profile into an allowlist-safe filter that the rescue_filter index can answer.

    The fields are written in the index's order: equality on the animal type and sex, $in on the
    breed parts, then the age range, which MongoDB's Equality, Sort, Range guideline puts last.
    An unknown key (the Reset button) returns {}, which matches every record.
    """
    profile = RESCUE_PROFILES.get(key)
    if profile is None:
        return {}
    return {
        # Grazioso Salvare trains dogs only. No listed breed appears on another animal type in
        # this data, so this changes no result today; it keeps a cat recorded with a dog breed by
        # mistake from ever reaching the client as a candidate.
        "animal_type": "Dog",
        "sex_upon_outcome": profile.sex,
        # breed_tokens is a list, and $in matches when any of its parts is one of these breeds,
        # so a "Labrador Retriever Mix" counts for water rescue.
        "breed_tokens": {"$in": list(profile.breeds)},
        # $gte and $lte together make an inclusive range: from min_weeks to max_weeks.
        "age_upon_outcome_in_weeks": {"$gte": profile.min_weeks, "$lte": profile.max_weeks},
    }


def cs340_filter(key: str) -> dict[str, Any]:
    """Returns the CS 340 notebook's regex query for a profile, exactly as it was written.

    Kept only as the baseline for the equivalence test and the explain() evidence; it is never
    sent by the dashboard, and the allowlist would refuse its $regex if anything tried.
    """
    profile = RESCUE_PROFILES.get(key)
    if profile is None:
        return {}
    pattern = "|".join(re.escape(breed) for breed in profile.breeds)
    return {
        "animal_type": "Dog",
        "breed": {"$regex": pattern, "$options": "i"},
        "sex_upon_outcome": profile.sex,
        "age_upon_outcome_in_weeks": {"$gte": profile.min_weeks, "$lte": profile.max_weeks},
    }
