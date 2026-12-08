"""Tests for the standalone dashboard: views against the real data, the page, and the response headers.

Programmer: Michael Soto
Date: November 26, 2026
Version: 2.5.3
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Prove the dashboard's behavior without a browser: one page of records per request (finding
    D1), a status line that tells results, no matches and an outage apart (finding D5) and names
    the filters behind them, counts from the aggregations, a capped and safe export, rows the grid
    can tell apart so a selection follows one animal, and a page served with its security headers
    and without a generator tag, by an app that needs neither Jupyter nor a deprecated table
    (finding D2).

Decision:
    The views are plain functions, so they run against the scratch database with the read-only
    dashboard account, using requests shaped like the grid's getRowsRequest. The page and headers
    are checked with Flask's test client, which serves the same responses a browser would get.
    The grid's row ids are worked out in the browser, which these tests cannot run, so they check
    the two things that decide them: the expression uses only what dash-ag-grid's interpreter can
    read, and every row carries its own record number.
"""

from __future__ import annotations

import sys
import warnings

import pytest
from pymongo import MongoClient

# The dashboard's app, callbacks, figures, layout and views, each tested without a browser.
from grazioso.app import SECURITY_HEADERS, create_app, host_name
from grazioso.app.callbacks import ShelterProvider, breed_caption, outcomes_panel, selected_panel
from grazioso.app.figures import breed_figure, map_figure
from grazioso.app.layout import build_grid, build_results, column_defs
from grazioso.app.views import (
    GRID_COLUMNS,
    ROW_FIELDS,
    TABLE_COLUMNS,
    SummaryView,
    breed_highlight,
    describe_filters,
    empty_status,
    export_filename,
    export_view,
    failure_status,
    name_note,
    outcome_note,
    profile_note,
    selection_details,
    sort_order,
    summary_view,
    table_view,
)
from grazioso.errors import DataAccessError, PermissionDeniedError, QueryTimeoutError
from grazioso.filters import MAX_TEXT
from grazioso.repository import AnimalShelter

NAME_CONTAINS = {"name": {"filterType": "text", "type": "contains", "filter": "ros"}}
WEEKS_PER = {"day": 1 / 7, "week": 1, "month": 52 / 12, "year": 52}


def age_in_weeks(age: str) -> float:
    """Reads an age such as "10 months" or "2 years" as weeks, the way the shelter's data counts it."""
    number, unit = age.split()
    return int(number) * WEEKS_PER[unit.rstrip("s")]


def test_app_builds_without_jupyter_or_deprecated_components():
    """create_app() registers twelve callbacks (six on the server, six in the browser) with no
    deprecation warning and no jupyter_dash."""
    with warnings.catch_warnings():
        warnings.simplefilter("error", DeprecationWarning)
        app = create_app(ShelterProvider(lambda: None))
    assert len(app.callback_map) == 12
    assert "jupyter_dash" not in sys.modules


def test_page_has_headers_title_and_no_generator_tag():
    """The served page carries the security headers, the dashboard's title, and no generator meta tag."""
    client = create_app(ShelterProvider(lambda: None)).server.test_client()
    response = client.get("/")
    html = response.get_data(as_text=True)
    for name, value in SECURITY_HEADERS.items():
        assert response.headers[name] == value
    assert "<title>Grazioso Salvare Rescue Finder</title>" in html
    assert '<html lang="en">' in html
    assert 'name="generator"' not in html.lower()


def test_caption_plurals():
    """The chart caption gets its plurals right, calls a profile's animals "candidate dogs" as the
    status line does, and says when only the largest breeds are shown."""
    one = SummaryView(breeds=[{"breed": "Beagle", "animals": 1}], breed_total=1, animals=1)
    many = SummaryView(breeds=[{"breed": "B", "animals": 2}] * 10, breed_total=815, animals=9999)
    assert breed_caption("water", one) == "Water Rescue: 1 candidate dog across 1 breed."
    assert (
        breed_caption("reset", many)
        == "All Animals: 9,999 animals across 815 breeds; showing the 10 largest."
    )


def test_grid_columns_lead_with_the_dog_and_name_stays_in_view():
    """The grid shows the seven fields staff compare, the dog's own details first, with Name pinned.

    Color and the record number are left to the selected-animal panel and the download, which
    still carry all nine fields.
    """
    columns = column_defs()
    assert [column["field"] for column in columns] == GRID_COLUMNS
    assert GRID_COLUMNS == [
        "name",
        "breed",
        "age_upon_outcome",
        "sex_upon_outcome",
        "outcome_type",
        "datetime",
        "animal_id",
    ]
    assert set(TABLE_COLUMNS) == {*GRID_COLUMNS, "color", "rec_num"}
    assert columns[0]["pinned"] == "left" and columns[0]["flex"] == 0
    assert [column["headerTooltip"] for column in columns][2:4] == ["Age at Outcome", "Sex at Outcome"]


def test_grid_offers_page_sizes_but_asks_for_small_blocks():
    """Staff can pick 10, 25 or 50 rows a page, while each server request stays a block of ten.

    The frame around the grid tells assets/grid.js the filter length the server accepts, so the
    filter boxes stop at the same limit instead of the server refusing a longer filter.
    """
    options = build_grid().dashGridOptions
    assert options["paginationPageSizeSelector"] == [10, 25, 50]
    assert options["paginationPageSize"] == options["cacheBlockSize"] == 10
    frame = next(part for part in build_results().children if getattr(part, "id", None) == "grid-frame")
    props = frame.to_plotly_json()["props"]
    assert props["data-max-text"] == str(MAX_TEXT) and props["data-grid-label"] == "results-heading"


def test_row_ids_use_only_what_the_grid_interpreter_reads():
    """getRowId must not call a JavaScript global: dash-ag-grid's interpreter has none, and
    String(...) gave every row the id "undefined", so paging made all ten rows look selected."""
    expression = build_grid().getRowId
    assert expression == "'' + params.data.rec_num"
    assert "(" not in expression


def test_age_sorts_by_weeks_not_by_text():
    """A sort on Age uses the age in weeks, so "2 years" comes after "10 months", not before it."""
    assert sort_order([{"colId": "age_upon_outcome", "sort": "asc"}]) == [
        ("age_upon_outcome_in_weeks", 1),
        ("rec_num", 1),
    ]
    assert sort_order([{"colId": "name", "sort": "desc"}]) == [("name", -1), ("rec_num", 1)]


def test_filters_are_described_in_words():
    """The status line names each column filter in plain words, dates by day and ranges by both ends."""
    assert describe_filters(None) == ""
    assert describe_filters(NAME_CONTAINS) == 'Name contains "ros"'
    model = {
        "sex_upon_outcome": {"filterType": "text", "type": "notEqual", "filter": "Spayed Female"},
        "datetime": {
            "filterType": "date",
            "type": "inRange",
            "dateFrom": "2015-01-01 00:00:00",
            "dateTo": "2015-12-31 00:00:00",
        },
        "rec_num": {"filterType": "number", "type": "greaterThan", "filter": 100},
    }
    assert describe_filters(model) == (
        'Sex at Outcome is not "Spayed Female"; Outcome Date from 2015-01-01 to 2015-12-31; Record > 100'
    )


def test_empty_results_say_why_and_how_back():
    """An empty result names its cause; when the cause is a column filter it says to clear it."""
    zzq = {"name": {"filterType": "text", "type": "contains", "filter": "zzq"}}
    by_filter = empty_status("water", zzq)
    assert by_filter.kind == "empty"
    assert by_filter.text == 'No Water Rescue candidates match Name contains "zzq".'
    assert by_filter.detail == "Clear filters to see every Water Rescue candidate again."
    assert empty_status("reset", zzq).detail == "Clear filters to see every animal again."
    assert (
        empty_status("mountain", {}).text
        == "No dogs fit the Mountain or Wilderness Rescue profile right now."
    )


def test_profile_note_states_the_rules_from_the_profile():
    """The line under the choices states sex, breeds and ages, using the full breed names only."""
    water = profile_note("water")
    assert water.startswith("Intact female Labrador Retriever, Chesapeake Bay Retriever or Newfoundland")
    assert "Chesa Bay Retr" not in water
    assert "26 to 156 weeks old (about 6 months to 3 years)" in water
    assert "Doberman Pinscher" in profile_note("disaster") and "Doberman Pinsch," not in profile_note(
        "disaster"
    )
    assert "cats and other animals included" in profile_note("reset")


def test_selected_animal_panel_shows_details_and_leaves_out_blanks():
    """The panel lists the selected animal's fields in order, says when it has no name, and is empty
    with no selection rather than showing a row nobody picked."""
    assert selection_details(None) == ("", [])
    # An unnamed Rottweiler with no outcome type on file.
    row = {
        "name": "",
        "breed": "Rottweiler",
        "age_upon_outcome": "2 years",
        "sex_upon_outcome": "Intact Male",
        "outcome_type": None,
        "datetime": "2016-05-21",
        "color": "Black/Tan",
        "animal_id": "A700001",
        "rec_num": 6021,
    }
    # A missing name gets a placeholder, a missing outcome type is left out, and the rest keep their order.
    name, details = selection_details(row)
    assert name == "No name on file"
    assert [label for label, _ in details] == [
        "Breed",
        "Age at Outcome",
        "Sex at Outcome",
        "Outcome Date",
        "Color",
        "Animal ID",
        "Record",
    ]
    # The sentence read to screen readers describes an unnamed animal instead of reading a placeholder.
    assert selected_panel(row)[1] == "Selected an animal with no name on file, Rottweiler."
    assert selected_panel({**row, "name": "Zeke"})[1] == "Selected Zeke, Rottweiler."
    assert selected_panel(None)[1] == ""


def test_breed_chart_marks_the_selected_animals_breed():
    """The selected animal's breed is the bar to color crimson, and the note says when it is not charted."""
    breeds = [{"breed": "Labrador Retriever Mix", "animals": 9}, {"breed": "Rottweiler", "animals": 4}]
    assert breed_highlight(breeds, {"breed": "Rottweiler"}) == (
        1,
        "The crimson bar is the selected animal's breed, Rottweiler.",
    )
    assert breed_highlight(breeds, {"breed": "Bloodhound"}) == (
        None,
        "The selected animal's breed, Bloodhound, is not among the breeds shown.",
    )
    assert breed_highlight(breeds, None) == (None, "")


def test_shelter_codes_are_explained_where_they_appear():
    """An asterisked name and an Rto-Adopt outcome each get the shelter's own meaning, and only then.

    Austin Animal Center's FAQ defines the asterisk; the city's monthly reports count Rto-Adopt
    with returns to owners. Nothing else is explained, because the data set defines nothing else.
    """
    assert "arrived without a name" in name_note({"name": "*Catalina"})
    assert name_note({"name": "Hazel"}) == name_note(None) == ""
    outcomes = [{"outcome": "Adoption", "animals": 3}, {"outcome": "Rto-Adopt", "animals": 1}]
    assert outcome_note(outcomes).startswith("Rto-Adopt counts as a return to owner")
    assert outcome_note(outcomes[:1]) == ""
    panel = outcomes_panel(outcomes)
    assert len(panel) == 2 and len(outcomes_panel(outcomes[:1])) == 1


@pytest.mark.mongo
def test_first_page_holds_one_page_not_the_collection(loaded):
    """The unfiltered view returns rows 0 to 10 of the grid's fields out of 9,999 (finding D1)."""
    _, dashboard = loaded
    view = table_view(dashboard, "reset", 0, 10, [], {})
    assert len(view.rows) == 10 and view.total == 9_999
    assert set(view.rows[0]) <= set(ROW_FIELDS)
    assert view.status.kind == "ok"
    assert view.status.text == "All Animals: 9,999 animals." and view.status.detail == ""


@pytest.mark.mongo
def test_every_row_carries_its_own_record_number(loaded):
    """The grid names rows by rec_num, so every row on two pages has one and no two share it."""
    _, dashboard = loaded
    rows = (
        table_view(dashboard, "reset", 0, 10, [], {}).rows
        + table_view(dashboard, "reset", 10, 20, [], {}).rows
    )
    numbers = [row["rec_num"] for row in rows]
    assert len(numbers) == 20 and len(set(numbers)) == 20


@pytest.mark.mongo
def test_profile_blocks_and_sorting(loaded):
    """Water Rescue's third block of ten holds its last 5 dogs, sorted by name as the grid asked."""
    _, dashboard = loaded
    sort = [{"colId": "name", "sort": "asc"}]
    first = table_view(dashboard, "water", 0, 10, sort, {})
    last = table_view(dashboard, "water", 20, 30, sort, {})
    assert (first.total, len(last.rows)) == (25, 5)
    named = [row["name"] for row in first.rows if "name" in row]
    assert named == sorted(named)
    by_age = table_view(dashboard, "water", 0, 25, [{"colId": "age_upon_outcome", "sort": "asc"}], {})
    weeks = [age_in_weeks(row["age_upon_outcome"]) for row in by_age.rows]
    assert weeks == sorted(weeks)  # as text, "2 years" would sort before "6 months"


@pytest.mark.mongo
def test_grid_filter_narrows_the_profile(loaded):
    """The Name filter "ros" narrows Water Rescue to its one dog named Rosa, as in the browser."""
    _, dashboard = loaded
    view = table_view(dashboard, "water", 0, 10, [], NAME_CONTAINS)
    assert [row["name"] for row in view.rows] == ["Rosa"]
    assert view.status.text == "Water Rescue: 1 candidate dog."
    assert view.status.detail == 'Filtered by Name contains "ros".'


@pytest.mark.mongo
def test_no_matches_bad_filters_and_bad_requests_have_their_own_messages(loaded):
    """No matches, a refused filter and an oversized block request each say so."""
    _, dashboard = loaded
    # A name no animal has: an "empty" status that names the profile.
    nothing = table_view(
        dashboard, "water", 0, 10, [], {"name": {"filterType": "text", "type": "contains", "filter": "zzq"}}
    )
    assert nothing.status.kind == "empty" and nothing.status.text.startswith(
        "No Water Rescue candidates match"
    )
    # A filter on a column the grid does not offer: a warning, and nothing sent to the server.
    refused = table_view(
        dashboard,
        "reset",
        0,
        10,
        [],
        {"location_lat": {"filterType": "number", "type": "equals", "filter": 1}},
    )
    assert refused.status.kind == "warning" and "cannot be filtered" in refused.status.text
    # A request for 5,000 rows at once: refused before any query runs.
    greedy = table_view(dashboard, "reset", 0, 5000, [], {})
    assert greedy.status.kind == "warning" and greedy.rows == []


@pytest.mark.mongo
def test_outage_is_reported_as_an_outage(loaded):
    """With the database unreachable the status line says so (finding D5)."""
    _, dashboard = loaded
    # Port 1 has no server, so every query fails after half a second.
    dead = MongoClient("127.0.0.1", 1, serverSelectionTimeoutMS=500)
    unreachable = AnimalShelter(dashboard._settings, client=dead)
    view = table_view(unreachable, "water", 0, 10, [], {})
    assert view.status.kind == "error" and view.status.text.startswith("Database unavailable.")
    assert summary_view(unreachable, "water", {}).status.kind == "error"
    dead.close()


@pytest.mark.mongo
def test_summary_counts_come_from_the_aggregations(loaded):
    """Mountain rescue's chart covers its 19 dogs, with outcomes adding up to the same 19."""
    _, dashboard = loaded
    view = summary_view(dashboard, "mountain", {})
    assert view.animals == 19 and sum(row["animals"] for row in view.breeds) <= 19
    assert sum(row["animals"] for row in view.outcomes) == 19
    assert summary_view(dashboard, "water", NAME_CONTAINS).animals == 1


@pytest.mark.mongo
def test_export_is_capped_and_named(loaded):
    """A profile exports all its dogs; the unfiltered view exports the first 1,000 and says so."""
    _, dashboard = loaded
    text, status = export_view(dashboard, "disaster", {}, [])
    assert text.count("\r\n") == 33  # heading plus 32 dogs
    assert status.text == "Downloaded 32 candidate dogs."
    capped_text, capped = export_view(dashboard, "reset", {}, [])
    assert capped_text.count("\r\n") == 1_001
    assert capped.text == "Downloaded the first 1,000 of 9,999 records; narrow the filters for the rest."
    assert export_filename("disaster") == "grazioso-disaster-candidates.csv"
    assert export_filename("reset") == "grazioso-all-animals.csv"


@pytest.mark.parametrize("host", ["localhost", "localhost:8050", "127.0.0.1:8050", "[::1]:8050"])
def test_this_machine_is_served(host):
    """Requests addressed to this machine by name or address are answered (version 2.5.2)."""
    client = create_app(ShelterProvider(lambda: None)).server.test_client()
    assert client.get("/", headers={"Host": host}).status_code == 200


@pytest.mark.parametrize("host", ["attacker.example", "attacker.example:8050", "127.0.0.1.attacker.example"])
def test_other_host_names_are_refused(host):
    """DNS rebinding sends the attacker's name in the Host header; the page and the callbacks refuse it."""
    client = create_app(ShelterProvider(lambda: None)).server.test_client()
    assert client.get("/", headers={"Host": host}).status_code == 400
    assert client.post("/_dash-update-component", json={}, headers={"Host": host}).status_code == 400


def test_host_name_strips_the_port():
    """The check compares names, so a port or an IPv6 bracket never decides the answer."""
    assert host_name("LocalHost:8050") == "localhost"
    assert host_name("[::1]:8050") == "[::1]"
    assert host_name("127.0.0.1") == "127.0.0.1"


def test_database_text_is_drawn_as_text_in_the_chart_and_map():
    """A breed or name saved with markup shows as characters; Plotly never reads it as a link (2.5.2)."""
    link = '<a href="https://attacker.example">Lab</a>'
    chart = breed_figure([{"breed": link, "animals": 2}])
    assert chart.data[0].y[0] == '&lt;a href="https://attacker.example"&gt;Lab&lt;/a&gt;'
    pin = map_figure(
        {"name": link, "breed": "<b>x</b>", "rec_num": 7, "location_lat": 30.5, "location_long": -97.5}
    )
    hover = pin.data[0].text[0]
    assert "<a" not in hover and "&lt;a" in hover and "&lt;b&gt;x" in hover
    assert hover.startswith("<b>") and hover.count("<br>") == 2  # only the dashboard's own tags remain


def test_failure_messages_never_show_server_text():
    """The status line words each failure with fixed text; the server's message stays in the log (CWE-209)."""
    leaked = "errmsg: collection aac.animals index rescue_filter"
    for error in (DataAccessError(leaked), QueryTimeoutError(leaked), PermissionDeniedError(leaked)):
        status = failure_status(error)
        assert "aac.animals" not in status.text and "rescue_filter" not in status.text
    assert failure_status(QueryTimeoutError(leaked)).kind == "warning"
    assert failure_status(DataAccessError(leaked)).text.startswith("Database unavailable.")
