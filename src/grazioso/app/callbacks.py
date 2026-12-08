"""The dashboard's callbacks: thin wrappers that pass control values to the views and unpack the answers.

Programmer: Michael Soto
Date: November 26, 2026
Version: 2.5.3
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Connect the page (layout.py) to the data (views.py), the controller part of the model, view,
    controller pattern the CS 340 notebook followed.

Decision:
    One database connection, opened by the read-only dashboard account on first use and reopened
    after a failure, so the page starts even while the database is down and recovers on its own
    when it comes back. The grid asks for each page itself (getRowsRequest); a change of rescue
    type cannot reach the grid that way, so a small client-side callback tells the grid to drop
    its cached pages, return to page one and clear the selection, which makes it ask again. That
    replaces the CS 340 code its own comments warned about, a table left parked on page forty of
    a nineteen-record result. Clearing the column filters works the same way, from the browser.

    The selected-animal panel follows the grid's selection only. Showing the first row of the
    page when nothing was selected looked like a selection nobody made, so with none the panel
    says how to choose one. The download note says the file is being prepared the moment Download
    is pressed, then what was saved; it describes one file, so it is cleared as soon as the rescue
    type, filters or sort change and it would describe a different view. While a result has more
    than one page, the table keeps a full page's height, so the last, shorter page does not make
    the panels below it jump.

    The breed chart colors the selected animal's breed crimson, the color of every other sign of
    the selection. Its counts are kept in a store, so a new selection only redraws the chart
    from them; the aggregations run again only when the rescue type or the filters change.
"""

from __future__ import annotations

import logging
import threading
from collections.abc import Callable

from dash import Dash, Input, Output, State, dcc, html, no_update

# The views do the database work and return plain values; these callbacks only wire them to the page.
from grazioso.app.figures import DATA_COLOR, SELECTED_COLOR, breed_figure, map_figure
from grazioso.app.views import (
    SummaryView,
    breed_highlight,
    export_filename,
    export_view,
    name_note,
    noun,
    outcome_note,
    profile_note,
    selection_details,
    summary_view,
    table_view,
)
from grazioso.config import load_settings
from grazioso.errors import DataAccessError, GraziosoError
from grazioso.repository import AnimalShelter
from grazioso.rescue import profile_label

LOG = logging.getLogger(__name__)

# Runs in the browser when the rescue type changes: the grid reloads from page one.
RELOAD_GRID = """
function (rescue) {
    dash_ag_grid.getApiAsync("animals-grid").then(function (api) {
        api.deselectAll();
        api.paginationGoToFirstPage();
        api.purgeInfiniteCache();
    });
    return rescue;
}
"""

# Runs in the browser when Clear filters is pressed. Setting the filter model to null empties
# every column's filter box and makes the grid ask the server for page one again.
CLEAR_FILTERS = """
function (clicks) {
    if (!clicks) {
        return window.dash_clientside.no_update;
    }
    dash_ag_grid.getApiAsync("animals-grid").then(function (api) {
        api.setFilterModel(null);
    });
    return clicks;
}
"""

# Hides Clear filters whenever the stored query has no column filter in it.
HIDE_CLEAR_FILTERS = """
function (query) {
    var model = (query && query.filterModel) || {};
    return Object.keys(model).length === 0;
}
"""

# Empties the download note when the view it described changes.
CLEAR_EXPORT_NOTE = """
function () {
    return "";
}
"""

# Says the file is on its way as soon as Download is pressed; the server's answer replaces it.
EXPORT_STARTED = """
function (clicks) {
    return clicks ? "Preparing the file..." : window.dash_clientside.no_update;
}
"""

# Keeps the table as tall as a full page while there is more than one page, so the last, shorter
# page does not pull everything below it upward. style.css multiplies --page-rows by the row height.
HOLD_PAGE_HEIGHT = """
function (info) {
    var rows = info && info.totalPages > 1 ? info.pageSize : 0;
    return {"--page-rows": String(rows)};
}
"""


class ShelterProvider:
    """Hands out one shared AnimalShelter, opening it on first use and again after a failure."""

    def __init__(self, factory: Callable[[], AnimalShelter] | None = None) -> None:
        """Takes a factory for tests; by default it opens the dashboard account from the environment."""
        self._factory = factory or (lambda: AnimalShelter(load_settings("dashboard")))
        self._shelter: AnimalShelter | None = None
        self._lock = threading.Lock()

    def get(self) -> AnimalShelter:
        """Returns the open shelter, connecting first if needed; raises DataAccessError if it cannot."""
        # The lock makes two requests that arrive together share one connection instead of opening two.
        with self._lock:
            if self._shelter is None:
                self._shelter = self._factory()
            return self._shelter

    def reset(self) -> None:
        """Drops the connection so the next request opens a fresh one."""
        with self._lock:
            if self._shelter is not None:
                self._shelter.close()
            self._shelter = None


def _status_class(kind: str) -> str:
    """Maps a status kind to its CSS class."""
    return f"status status-{kind}"


def status_children(text: str, detail: str = "") -> list:
    """Draws the status line: the answer in strong text, then the detail (the filters) after it."""
    children: list = [html.Strong(text)]
    if detail:
        children += [" ", html.Span(detail, className="status-detail")]
    return children


def breed_caption(rescue: str, view: SummaryView) -> str:
    """Words the chart caption with correct plurals, saying when only the largest breeds are shown.

    It names the animals the way the status line does ("candidate dogs" for a profile), so the
    two lines never describe the same 25 dogs in different words.
    """
    # Pick singular or plural, then say whether the chart shows every breed or only the largest.
    breeds = "breed" if view.breed_total == 1 else "breeds"
    shown = len(view.breeds)
    if shown < view.breed_total:
        tail = f"; showing the {shown} largest"
    else:
        tail = "" if shown == 1 else f"; showing all {shown}"
    animals = noun(rescue, view.animals)
    return f"{profile_label(rescue)}: {view.animals:,} {animals} across {view.breed_total:,} {breeds}{tail}."


def count_table(
    rows: list[dict], key: str, label: str, caption: str = "", class_name: str = "counts"
) -> html.Table:
    """Builds a two-column table of names and counts, used for the outcomes and the chart's text version."""
    # One row per name, with its count right-aligned and written with thousands separators.
    body = [html.Tr([html.Td(row[key]), html.Td(f"{row['animals']:,}", className="number")]) for row in rows]
    head = html.Tr([html.Th(label, scope="col"), html.Th("Animals", scope="col", className="number")])
    children = ([html.Caption(caption)] if caption else []) + [html.Thead(head), html.Tbody(body)]
    return html.Table(className=class_name, children=children)


def outcomes_panel(outcomes: list[dict]) -> list:
    """Builds the outcome counts table, followed by a note when a shelter code needs explaining."""
    note = outcome_note(outcomes)
    table = count_table(outcomes, "outcome", "Outcome", class_name="counts outcomes")
    return [table, html.P(note, className="caption outcome-note")] if note else [table]


def breakable(value: str) -> list:
    """Lets a long value such as "Labrador Retriever/Staffordshire" wrap after each slash.

    A slash joins two breeds or two colors with no space, so without a break opportunity the
    browser could only split the second word in the middle to fit the panel.
    """
    # Put a word-break opportunity (<wbr>) after every slash except the last part.
    parts = value.split("/")
    children: list = []
    for part in parts[:-1]:
        children += [part + "/", html.Wbr()]
    return [*children, parts[-1]]


def selected_panel(row: dict | None) -> tuple[list, str]:
    """Returns the selected-animal panel's contents and the sentence announced to screen readers."""
    # The view supplies the name and the (label, value) pairs; this function only lays them out.
    name, details = selection_details(row)
    if not row:
        empty = [
            html.P("No animal selected.", className="empty-title"),
            html.P(
                "Select a row in the table to see its details and where it was found.", className="caption"
            ),
        ]
        return empty, ""
    # Each detail is a term and its value in a description list, so screen readers pair them.
    items = [
        html.Div([html.Dt(label), html.Dd(breakable(value))], className="detail") for label, value in details
    ]
    breed = row.get("breed") or "breed not on file"
    # "Selected No name on file" reads as a name when spoken, so an unnamed animal is described.
    who = name if row.get("name") else "an animal with no name on file"
    note = name_note(row)
    panel = [html.P(name, className="animal-name")]
    panel += [html.P(note, className="caption name-note")] if note else []
    return [*panel, html.Dl(items, className="details")], f"Selected {who}, {breed}."


def register_callbacks(app: Dash, provider: ShelterProvider) -> None:
    """Attaches every callback to `app`, all reading through `provider`."""

    def shelter_or_none() -> AnimalShelter | None:
        """Returns the shelter, or None when the database cannot be reached right now."""
        try:
            return provider.get()
        except GraziosoError as exc:
            LOG.error("dashboard cannot reach the database: %s", exc)
            provider.reset()
            return None

    # Browser-side callbacks: small JavaScript functions that change the page without a server round trip.
    app.clientside_callback(
        RELOAD_GRID,
        Output("grid-reloaded", "data"),
        Input("rescue-type", "value"),
        prevent_initial_call=True,
    )
    app.clientside_callback(
        CLEAR_FILTERS,
        Output("filters-cleared", "data"),
        Input("clear-filters", "n_clicks"),
        prevent_initial_call=True,
    )
    app.clientside_callback(
        HIDE_CLEAR_FILTERS, Output("clear-filters", "hidden"), Input("grid-query", "data")
    )
    app.clientside_callback(
        CLEAR_EXPORT_NOTE,
        Output("export-note", "children", allow_duplicate=True),
        Input("rescue-type", "value"),
        Input("grid-query", "data"),
        prevent_initial_call=True,
    )
    app.clientside_callback(
        EXPORT_STARTED,
        Output("export-note", "children", allow_duplicate=True),
        Input("export-button", "n_clicks"),
        prevent_initial_call=True,
    )
    app.clientside_callback(
        HOLD_PAGE_HEIGHT, Output("grid-frame", "style"), Input("animals-grid", "paginationInfo")
    )

    # Server-side callbacks: each one runs Python when its inputs change and fills its outputs.
    @app.callback(Output("profile-note", "children"), Input("rescue-type", "value"))
    def update_profile_note(rescue):
        """States what the chosen rescue type selects, under the choices."""
        return profile_note(rescue)

    @app.callback(
        Output("animals-grid", "getRowsResponse"),
        Output("status", "children"),
        Output("status", "className"),
        Output("grid-query", "data"),
        Input("animals-grid", "getRowsRequest"),
        State("rescue-type", "value"),
        State("grid-query", "data"),
    )
    def load_rows(request, rescue, query):
        """Answers the grid's request for one page, and updates the status line and the stored query."""
        # Nothing to answer until the grid asks for a page.
        if not request:
            return no_update, no_update, no_update, no_update
        # Keep the grid's filters and sort, and store them only if they changed, so the summary and
        # export callbacks rerun only when the query really changed.
        filter_model = request.get("filterModel") or {}
        sort_model = request.get("sortModel") or []
        latest = {"filterModel": filter_model, "sortModel": sort_model}
        stored = no_update if latest == query else latest
        # No database: an empty page and a status line that says why.
        shelter = shelter_or_none()
        if shelter is None:
            text = (
                "Database unavailable. The dashboard will reconnect when it is back; try again in a minute."
            )
            return {"rowData": [], "rowCount": 0}, status_children(text), _status_class("error"), stored
        # Ask the view for exactly the rows on this page, with the rescue type, sort and filters.
        view = table_view(
            shelter,
            rescue,
            int(request.get("startRow", 0)),
            int(request.get("endRow", 10)),
            sort_model,
            filter_model,
        )
        # A database error drops the connection, so the next request opens a fresh one.
        if view.status.kind == "error":
            provider.reset()
        # Hand the rows and the total back to the grid, which sizes its pages from the total.
        response = {"rowData": view.rows, "rowCount": view.total}
        status = status_children(view.status.text, view.status.detail)
        return response, status, _status_class(view.status.kind), stored

    @app.callback(
        Output("breed-data", "data"),
        Output("breed-caption", "children"),
        Output("breed-table", "children"),
        Output("outcomes", "children"),
        Input("rescue-type", "value"),
        Input("grid-query", "data"),
    )
    def update_summary(rescue, query):
        """Stores the breed counts, then fills their text version and the outcome table (two aggregations)."""
        shelter = shelter_or_none()
        if shelter is None:
            return None, "Database unavailable, so there is nothing to chart.", None, None
        # Two aggregations over the same filters as the grid: breed counts and outcome counts.
        view = summary_view(shelter, rescue, (query or {}).get("filterModel"))
        if view.status is not None:
            return None, view.status.text, None, None
        if view.animals == 0:
            return None, "No animals match, so there are no breeds to chart.", None, None
        # The counts go to a store for the chart; the caption, a text table and the outcomes show now.
        caption = breed_caption(rescue, view)
        return (
            view.breeds,
            caption,
            count_table(view.breeds, "breed", "Breed", caption=caption),
            outcomes_panel(view.outcomes),
        )

    @app.callback(
        Output("breed-chart", "figure"),
        Output("breed-chart", "style"),
        Output("breed-highlight", "children"),
        Input("breed-data", "data"),
        Input("animals-grid", "selectedRows"),
    )
    def draw_breed_chart(breeds, selected):
        """Draws the stored breed counts, with the selected animal's breed in crimson and a note saying so."""
        # Hide the chart when there is nothing to draw.
        if not breeds:
            return breed_figure([]), {"display": "none"}, ""
        # Find the selected animal's breed among the bars and color only that bar crimson.
        index, note = breed_highlight(breeds, (selected or [None])[0])
        figure = breed_figure(breeds)
        figure.update_traces(
            marker_color=[SELECTED_COLOR if i == index else DATA_COLOR for i in range(len(breeds))]
        )
        return figure, {}, note

    @app.callback(
        Output("selected-animal", "children"),
        Output("selection-summary", "children"),
        Output("location-map", "figure"),
        Output("map-caption", "children"),
        Input("animals-grid", "selectedRows"),
    )
    def update_selection(selected):
        """Fills the selected-animal panel and centers the map on that animal, or says how to pick one."""
        # The grid allows one selected row; with none selected the panel explains how to pick one.
        row = (selected or [None])[0]
        panel, summary = selected_panel(row)
        if not row:
            return panel, summary, map_figure(None), "The map shows Austin until an animal is selected."
        # Some records have no coordinates; the map then stays on Austin and says so.
        if not isinstance(row.get("location_lat"), (int, float)):
            return panel, summary, map_figure(None), "No location is on file for this animal."
        return panel, summary, map_figure(row), "Centered on the location the shelter recorded."

    @app.callback(
        Output("download", "data"),
        Output("export-note", "children"),
        Input("export-button", "n_clicks"),
        State("rescue-type", "value"),
        State("grid-query", "data"),
        prevent_initial_call=True,
    )
    def download(n_clicks, rescue, query):
        """Sends the current view as a CSV file, at most 1,000 records, with formula-safe cells."""
        shelter = shelter_or_none()
        if shelter is None:
            return no_update, "Nothing was downloaded: the database is unavailable."
        # Export the same filters and sort the grid is showing, not just the visible page.
        query = query or {}
        try:
            text, status = export_view(shelter, rescue, query.get("filterModel"), query.get("sortModel"))
        except DataAccessError:
            provider.reset()
            return no_update, "Nothing was downloaded: the database is unavailable."
        # No text means nothing matched or the export was refused; the note says which.
        if text is None:
            return no_update, status.text
        # Otherwise the browser downloads the CSV under a dated file name.
        return dcc.send_string(text, export_filename(rescue)), status.text
