"""What each dashboard panel shows, computed from the database and returned as plain data.

Programmer: Michael Soto
Date: November 26, 2026
Version: 2.5.3
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Hold the dashboard's logic (which records, which block of rows, which counts, what the
    status line and the selected-animal panel say) in functions that take an AnimalShelter or a
    row and return data, so they can be tested against the real database without a browser. The
    Dash callbacks only unpack them.

Decision:
    Every view answers in one of three states, and the status line says which: results, "no
    animals match", or "database unavailable". CS 340 showed the same empty table for all three
    (finding D5). Paging, sorting and filtering happen on the server (finding D1): the grid asks
    for rows startRow to endRow, and the browser receives that block of the fields the page shows
    plus the coordinates the map needs, never the collection. A database failure is worded with
    fixed text chosen by its type, never with the error's own message (version 2.5.2, CWE-209).

    The grid shows the seven fields staff compare when choosing a dog, the dog's own details
    first; color and the record number move to the selected-animal panel and the download. The
    status line names any column filters in words, and an empty result says which choice caused
    it, so the way back (clear the filters) is never a guess. Age is stored as text ("1 year",
    "10 months"), which sorts alphabetically, so a sort on age uses the age in weeks instead.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from grazioso.errors import DataAccessError, InvalidQueryError, PermissionDeniedError, QueryTimeoutError
from grazioso.export import MAX_ROWS, to_csv
from grazioso.fields import FIELDS
from grazioso.filters import combine, parse_filter_model
from grazioso.query import check_sort
from grazioso.repository import AnimalShelter
from grazioso.rescue import RESCUE_PROFILES, RESET, profile_label, rescue_filter

# Every field the page shows or downloads, in the order staff read them: the dog first, then
# the outcome, then the identifiers. The column filters may use only these fields.
TABLE_COLUMNS = [
    "name",
    "breed",
    "age_upon_outcome",
    "sex_upon_outcome",
    "outcome_type",
    "datetime",
    "animal_id",
    "color",
    "rec_num",
]
# The grid's columns: the fields above minus color and the record number, which the
# selected-animal panel shows, so the table fits beside that panel on a laptop screen.
GRID_COLUMNS = TABLE_COLUMNS[:7]
# The map needs coordinates for the selected row; they travel with each row but are not columns.
ROW_FIELDS = [*TABLE_COLUMNS, "location_lat", "location_long"]
MAX_BLOCK = 100  # the most rows the grid may request at once; it asks for 10 to 50
# A sort on a text field that holds a quantity is answered from the field holding the number.
SORT_FIELDS = {"age_upon_outcome": "age_upon_outcome_in_weeks"}
# How the status line words each grid filter type, by kind of column; {0} is the value and {1}
# the second value of a range.
TEXT_WORDS = {"contains": 'contains "{0}"', "equals": 'is "{0}"', "notEqual": 'is not "{0}"'}
DATE_WORDS = {
    "equals": "on {0}",
    "lessThan": "before {0}",
    "greaterThan": "after {0}",
    "inRange": "from {0} to {1}",
}
NUMBER_WORDS = {
    "equals": "= {0}",
    "notEqual": "is not {0}",
    "lessThan": "< {0}",
    "lessThanOrEqual": "<= {0}",
    "greaterThan": "> {0}",
    "greaterThanOrEqual": ">= {0}",
    "inRange": "from {0} to {1}",
}


@dataclass
class Status:
    """The status line: its main sentence, its kind ("ok", "empty", "warning" or "error"), and a detail.

    The main sentence is the answer (for example "Water Rescue: 25 candidate dogs."); the detail,
    when there is one, names the column filters behind it and is drawn in lighter text.
    """

    text: str
    kind: str = "ok"
    detail: str = ""


@dataclass
class TableView:
    """One block of grid rows, the number of matching records, and the status line."""

    rows: list[dict[str, Any]]
    total: int
    status: Status


@dataclass
class SummaryView:
    """The breed chart's data and the outcome counts for the current filters."""

    breeds: list[dict[str, Any]] = field(default_factory=list)
    breed_total: int = 0
    animals: int = 0
    outcomes: list[dict[str, Any]] = field(default_factory=list)
    status: Status | None = None


def failure_status(exc: DataAccessError) -> Status:
    """Words a database failure for staff with fixed text chosen by its type.

    The exception's own message is never shown: before version 2.5.2 the status line printed it,
    and for some server errors it carried MongoDB's own text, which can name databases,
    collections and query details (CWE-209). The details stay in the log.
    """
    if isinstance(exc, QueryTimeoutError):
        return Status("The search took too long and was stopped. Try a narrower filter.", "warning")
    if isinstance(exc, PermissionDeniedError):
        return Status(
            "Database unavailable: the dashboard's account was refused. Tell the administrator.", "error"
        )
    return Status("Database unavailable. Try again in a minute; the dashboard reconnects by itself.", "error")


def noun(rescue: str, count: int) -> str:
    """Returns "candidate dogs" for a rescue profile and "animals" for the unfiltered view."""
    if rescue in RESCUE_PROFILES:
        return "candidate dog" if count == 1 else "candidate dogs"
    return "animal" if count == 1 else "animals"


def current_filter(rescue: str, filter_model: dict | None) -> dict[str, Any]:
    """Joins the rescue profile with the grid's column filters into one allowlisted filter."""
    return combine(rescue_filter(rescue), parse_filter_model(filter_model, TABLE_COLUMNS))


def describe_filters(filter_model: dict | None) -> str:
    """Words the grid's column filters for the status line, for example 'Name contains "ros"'.

    It runs only after parse_filter_model has accepted the same model, so every entry here is
    one the server understood; anything else is left out rather than guessed at. Dash draws the
    result as text, so a filter value can never become markup.
    """
    parts = []
    for column, entry in (filter_model or {}).items():
        if column not in FIELDS or not isinstance(entry, dict):
            continue
        kind = entry.get("filterType")
        if kind == "date":
            words = DATE_WORDS
            values = [str(entry.get(key) or "")[:10] for key in ("dateFrom", "dateTo")]
        elif kind == "number":
            words, values = NUMBER_WORDS, [entry.get("filter"), entry.get("filterTo")]
        else:
            words, values = TEXT_WORDS, [entry.get("filter"), None]
        template = words.get(entry.get("type"))
        if template:
            parts.append(f"{FIELDS[column].label} {template.format(*values)}")
    return "; ".join(parts)


def empty_status(rescue: str, filter_model: dict | None) -> Status:
    """Words an empty result by its cause, the column filters or the profile itself, with the way back."""
    label = profile_label(rescue)
    described = describe_filters(filter_model)
    profile = rescue in RESCUE_PROFILES
    if described:
        text = f"No {label} candidates match {described}." if profile else f"No animals match {described}."
        everyone = f"every {label} candidate" if profile else "every animal"
        return Status(text, "empty", f"Clear filters to see {everyone} again.")
    if profile:
        return Status(f"No dogs fit the {label} profile right now.", "empty")
    return Status("There are no animal records to show.", "empty")


def _full_names(breeds: tuple[str, ...]) -> list[str]:
    """Drops the data set's abbreviations ("Chesa Bay Retr") when the full name is listed too.

    An abbreviation here is a name whose words are each the start of the matching word of
    another listed name, which is how the shelter shortened every breed the profiles name.
    """

    def abbreviates(short: str, full: str) -> bool:
        """True when `short` is `full` with one or more of its words cut short."""
        a, b = short.split(), full.split()
        return short != full and len(a) == len(b) and all(y.startswith(x) for x, y in zip(a, b, strict=True))

    return [name for name in breeds if not any(abbreviates(name, other) for other in breeds)]


def _age_words(weeks: float) -> str:
    """Turns an age in weeks into the months or years staff would say, rounded to a whole number."""
    if weeks < 52:
        months = round(weeks * 7 / 30.44)
        return f"{months} month" if months == 1 else f"{months} months"
    years = round(weeks / 52)
    return f"{years} year" if years == 1 else f"{years} years"


def profile_note(rescue: str) -> str:
    """Says in one sentence what a rescue type selects, written from the profile so the two cannot drift.

    Staff should not have to remember which sex, breeds and ages each choice means, so the line
    under the choices states them.
    """
    profile = RESCUE_PROFILES.get(rescue)
    if profile is None:
        return (
            "Every outcome record, cats and other animals included. "
            "Choose a rescue type to see the dogs that fit its profile."
        )
    names = _full_names(profile.breeds)
    breeds = names[0] if len(names) == 1 else ", ".join(names[:-1]) + " or " + names[-1]
    return (
        f"{profile.sex.capitalize()} {breeds}, mixes included, "
        f"{profile.min_weeks:g} to {profile.max_weeks:g} weeks old "
        f"(about {_age_words(profile.min_weeks)} to {_age_words(profile.max_weeks)})."
    )


# The selected-animal panel lists these fields under the animal's name, in this order.
DETAIL_FIELDS = [
    "breed",
    "age_upon_outcome",
    "sex_upon_outcome",
    "outcome_type",
    "datetime",
    "color",
    "animal_id",
    "rec_num",
]


def selection_details(row: dict[str, Any] | None) -> tuple[str, list[tuple[str, str]]]:
    """Returns the selected animal's name and its details as (label, value) pairs; ("", []) for none.

    A field with no value on file is left out instead of shown blank. The panel draws every value
    as text, so nothing from the database is ever read as markup.
    """
    if not row:
        return "", []
    name = str(row.get("name") or "No name on file")
    pairs = [
        (FIELDS[field].label, str(row[field])) for field in DETAIL_FIELDS if row.get(field) not in (None, "")
    ]
    return name, pairs


def name_note(row: dict[str, Any] | None) -> str:
    """Explains the shelter's asterisk before a name, which its own FAQ defines.

    Austin Animal Center marks a name with "*" when the animal arrived without one and staff
    named it. The name is shown as the shelter recorded it, and this note says what the mark means.
    """
    if row and str(row.get("name") or "").startswith("*"):
        return "The asterisk means the animal arrived without a name and shelter staff named it."
    return ""


def outcome_note(outcomes: list[dict[str, Any]]) -> str:
    """Explains Rto-Adopt when it appears, the one outcome type whose name does not explain itself.

    The data set publishes no definitions. The city's monthly Animal Services reports give one
    total for animals "returned to their owners (RTOs and RTO-Adopt)", so the note says only that.
    """
    if any(str(row.get("outcome", "")).lower() == "rto-adopt" for row in outcomes):
        return "Rto-Adopt counts as a return to owner (RTO); the city's reports total the two together."
    return ""


def breed_highlight(breeds: list[dict[str, Any]], row: dict[str, Any] | None) -> tuple[int | None, str]:
    """Finds the selected animal's breed among the charted bars; returns that bar's index and a note.

    The chart shows only the largest breeds, so when the selected animal's breed is not among
    them the note says so, instead of leaving every bar blue with no explanation.
    """
    if not row or not row.get("breed"):
        return None, ""
    breed = str(row["breed"])
    names = [str(item["breed"]) for item in breeds]
    if breed in names:
        return names.index(breed), f"The crimson bar is the selected animal's breed, {breed}."
    return None, f"The selected animal's breed, {breed}, is not among the breeds shown."


def to_row(record: dict[str, Any]) -> dict[str, Any]:
    """Formats a record for the grid: the outcome date as a day, no _id, coordinates kept for the map.

    The time of day of an outcome does not help anyone choose a dog, and dropping it keeps the
    date column narrow enough for the grid to fit beside the selected-animal panel.
    """
    row = {key: value for key, value in record.items() if key != "_id"}
    if isinstance(row.get("datetime"), datetime):
        row["datetime"] = row["datetime"].strftime("%Y-%m-%d")
    return row


def sort_order(sort_model: list[dict[str, str]] | None) -> list[tuple[str, int]]:
    """Turns the grid's sortModel into an allowlisted sort, ending with rec_num so blocks never overlap.

    A column in SORT_FIELDS is sorted by its numeric twin, so "2 years" comes after "10 months".
    """
    order = [
        (SORT_FIELDS.get(item.get("colId"), item.get("colId")), 1 if item.get("sort") == "asc" else -1)
        for item in (sort_model or [])
    ][:2]
    if not any(column == "rec_num" for column, _ in order):
        order.append(("rec_num", 1))
    return check_sort(order) or [("rec_num", 1)]


def table_view(
    shelter: AnimalShelter,
    rescue: str,
    start_row: int,
    end_row: int,
    sort_model: list[dict[str, str]] | None,
    filter_model: dict | None,
) -> TableView:
    """Returns rows start_row to end_row of the matching records, the total, and the status line."""
    label = profile_label(rescue)
    # The row range comes from the browser, so it is checked before it reaches the database.
    if not 0 <= start_row < end_row or end_row - start_row > MAX_BLOCK:
        return TableView([], 0, Status("The grid asked for rows it cannot have.", "warning"))
    try:
        # Build one validated filter from the rescue type and the column filters, count every match,
        # then read only this page's rows, with only the fields the page needs.
        query = current_filter(rescue, filter_model)
        total = shelter.count(query)
        projection = {**{name: 1 for name in ROW_FIELDS}, "_id": 0}
        records = shelter.read(
            query, projection, sort=sort_order(sort_model), skip=start_row, limit=end_row - start_row
        )
    except InvalidQueryError as exc:
        return TableView([], 0, Status(f"That column filter can't be used: {exc}", "warning"))
    except DataAccessError as exc:
        return TableView([], 0, failure_status(exc))
    # The status line: why nothing matched, or how many matched and which filters applied.
    if total == 0:
        status = empty_status(rescue, filter_model)
    else:
        described = describe_filters(filter_model)
        status = Status(
            f"{label}: {total:,} {noun(rescue, total)}.",
            "ok",
            f"Filtered by {described}." if described else "",
        )
    return TableView([to_row(record) for record in records], total, status)


def summary_view(shelter: AnimalShelter, rescue: str, filter_model: dict | None) -> SummaryView:
    """Returns the top breeds and the outcome counts, both computed by aggregation on the server."""
    try:
        # The same filter as the grid, so the chart and the table always describe the same animals.
        query = current_filter(rescue, filter_model)
        breeds = shelter.breed_counts(query, top=10)
        outcomes = shelter.outcome_counts(query)
    except InvalidQueryError:
        # The status line above the grid already explains a refused filter, so the chart caption
        # points to it instead of repeating the validator's words.
        return SummaryView(status=Status("Nothing to chart until the column filter can be used.", "warning"))
    except DataAccessError:
        return SummaryView(status=Status("Database unavailable, so there is nothing to chart.", "error"))
    return SummaryView(breeds["top"], breeds["breeds"], breeds["animals"], outcomes)


def export_view(
    shelter: AnimalShelter, rescue: str, filter_model: dict | None, sort_model: list[dict[str, str]] | None
) -> tuple[str | None, Status]:
    """Returns the CSV text for the current view (at most MAX_ROWS records) and a status note."""
    try:
        # The grid's filter and sort, but every column and up to MAX_ROWS records, not one page.
        query = current_filter(rescue, filter_model)
        total = shelter.count(query)
        projection = {**{name: 1 for name in TABLE_COLUMNS}, "_id": 0}
        records = shelter.read(query, projection, sort=sort_order(sort_model), limit=MAX_ROWS)
    except InvalidQueryError as exc:
        return None, Status(f"Nothing was downloaded: {exc}", "warning")
    except DataAccessError:
        return None, Status("Nothing was downloaded: the database is unavailable.", "error")
    # Column headings are the labels staff see in the grid; to_csv makes every cell formula-safe.
    headings = [FIELDS[name].label for name in TABLE_COLUMNS]
    text = to_csv(records, TABLE_COLUMNS, headings)
    # Say plainly when the file holds only the first MAX_ROWS of a larger result.
    if total > MAX_ROWS:
        return text, Status(
            f"Downloaded the first {MAX_ROWS:,} of {total:,} records; narrow the filters for the rest."
        )
    return text, Status(f"Downloaded {total:,} {noun(rescue, total)}.")


def export_filename(rescue: str) -> str:
    """Names the download after the rescue type, for example grazioso-water-candidates.csv."""
    key = rescue if rescue in RESCUE_PROFILES else RESET
    return f"grazioso-{'all-animals' if key == RESET else key + '-candidates'}.csv"
