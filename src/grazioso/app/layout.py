"""The dashboard's page structure: header, rescue type, the table beside the selected animal, then context.

Programmer: Michael Soto
Date: November 26, 2026
Version: 2.5.3
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Keep the parts of the CS 340 layout staff already know (the rescue type choices, the data
    table, the breed chart and the map) and arrange them around the task: choose a rescue type,
    read the matching dogs, select one, and see its details and where it was found without
    scrolling away from the table.

Decision:
    The radio buttons stay radio buttons, styled as one segmented control, with a line under them
    that states what the chosen profile selects. A status line with role="status" announces each
    result, including "no animals match" and "database unavailable". The table is an AG Grid in
    its infinite row model: Dash 4 marks its own DataTable for removal in a future major version,
    and moving off one deprecated package (jupyter_dash, finding D2) only to land on another
    would repeat the mistake. The grid asks the server for one page at a time and describes its
    filters as structured JSON rather than text. Each column offers a short list of filter types
    and one condition, which is all grazioso.filters accepts.

    The table and a selected-animal panel sit side by side on a laptop screen, and the panel
    holds the map. Below the table, as in CS 340, a selection changed a map about 870 pixels
    down the page, so choosing a row appeared to do nothing. The breed chart and the outcome
    counts describe the whole view rather than one dog, so they follow as context. On narrower
    screens the same order stacks: table, selected animal, map, context.

    The header shows the dog emblem from Grazioso Salvare's logo; the full logo's lettering
    could not be read at header size and repeated the page title. The CS 340 header named the
    course and a Codio user name; this one names the client and the task, and the footer credits
    the developer.
"""

from __future__ import annotations

import dash_ag_grid as dag
from dash import dcc, html

from grazioso.app.figures import map_figure
from grazioso.app.views import GRID_COLUMNS
from grazioso.fields import DATE, FIELDS, INT, NUMBER
from grazioso.filters import DATE_TYPES, MAX_TEXT, NUMBER_TYPES, TEXT_TYPES
from grazioso.rescue import RESCUE_PROFILES, RESET

RESCUE_OPTIONS = [{"label": profile.label, "value": key} for key, profile in RESCUE_PROFILES.items()]
RESCUE_OPTIONS.append({"label": "All Animals", "value": RESET})
PAGE_SIZE = 10
# Rows per page staff can choose; the grid still asks the server for blocks of PAGE_SIZE rows,
# so a longer page is a few small requests, never the collection.
PAGE_SIZES = [10, 25, 50]
NO_NAME = "No name on file"
# Shorter headers for the grid, where width is scarce; the full field label stays in each
# header's tooltip, the selected-animal panel and the downloaded file.
SHORT_HEADERS = {
    "age_upon_outcome": "Age",
    "sex_upon_outcome": "Sex",
    "outcome_type": "Outcome",
    "datetime": "Date",
}
# Minimum widths that fit the longest common value ("No name on file", "Return to Owner"), and
# that together (877 pixels with the selection column) let all seven columns sit beside the
# selected-animal panel from 1,280 pixels wide. Wider screens share out the extra space.
WIDTHS = {
    "name": 132,
    "breed": 150,
    "age_upon_outcome": 90,
    "sex_upon_outcome": 120,
    "outcome_type": 135,
    "datetime": 100,
    "animal_id": 100,
}


def column_defs() -> list[dict]:
    """Builds the grid's columns from the field catalog, each with only the filters the server accepts.

    Name is pinned on the left so it stays in view while a phone scrolls the other columns.
    """
    columns = []
    for name in GRID_COLUMNS:
        spec = FIELDS[name]
        column: dict = {
            "field": name,
            "headerName": SHORT_HEADERS.get(name, spec.label),
            "headerTooltip": spec.label,
            "minWidth": WIDTHS.get(name, 120),
        }
        if spec.kind in (INT, NUMBER):
            column |= {
                "filter": "agNumberColumnFilter",
                "type": "rightAligned",
                "filterParams": {"filterOptions": [*NUMBER_TYPES, "inRange"], "maxNumConditions": 1},
            }
        elif spec.kind == DATE:
            # The browser's date box needs about 150 pixels and was cut off in the filter row, so
            # the date filter opens from the column header's menu instead.
            column |= {
                "filter": "agDateColumnFilter",
                "filterParams": {"filterOptions": sorted(DATE_TYPES), "maxNumConditions": 1},
                "floatingFilter": False,
            }
        else:
            column |= {
                "filter": "agTextColumnFilter",
                "filterParams": {
                    "filterOptions": sorted(TEXT_TYPES),
                    "maxNumConditions": 1,
                    "debounceMs": 400,
                },
            }
        if name == "name":
            # A pinned column ignores flex and would take AG Grid's default 200 pixels. A blank
            # name reads "No name on file" in muted text, the wording the selected-animal panel
            # uses, instead of an empty cell; the condition on params.data skips rows still loading.
            column |= {
                "pinned": "left",
                "flex": 0,
                "width": WIDTHS[name],
                "valueFormatter": {"function": f"params.data && !params.value ? '{NO_NAME}' : params.value"},
                "cellClassRules": {"no-name": "params.data && !params.value"},
            }
        if name == "breed":
            column["flex"] = 2
        columns.append(column)
    return columns


def build_grid() -> dag.AgGrid:
    """Returns the grid: infinite row model, blocks of ten rows per server request, single-row selection.

    Staff can show 10, 25 or 50 rows a page; 10 is the default. getRowId names each row by its
    record number, so a selection follows that animal across pages and sorts. dash-ag-grid reads
    the expression with its own small interpreter rather than as JavaScript, and that interpreter
    has no String(); a call to it gave every row the id "undefined", which made all ten rows of
    the next page look selected. Adding the number to an empty string uses only an operator,
    which the interpreter does handle, and AG Grid requires the id to be a string.
    """
    return dag.AgGrid(
        id="animals-grid",
        columnDefs=column_defs(),
        # Every column can be sorted, resized and filtered from a box under its header.
        defaultColDef={"sortable": True, "resizable": True, "floatingFilter": True, "flex": 1},
        # Infinite row model: the grid asks the server for one block of rows at a time.
        rowModelType="infinite",
        getRowId="'' + params.data.rec_num",
        dashGridOptions={
            # Pages of 10, 25 or 50 rows, each block fetched from the server as it is needed.
            "pagination": True,
            "paginationPageSize": PAGE_SIZE,
            "paginationPageSizeSelector": PAGE_SIZES,
            "cacheBlockSize": PAGE_SIZE,
            "maxBlocksInCache": 20,
            # One row at a time, by its checkbox or by clicking the row; the checkbox column stays left.
            "rowSelection": {"mode": "singleRow", "checkboxes": True, "enableClickSelection": True},
            "selectionColumnDef": {"pinned": "left", "headerTooltip": "Select an animal"},
            # The grid grows to fit its rows instead of scrolling inside a fixed box.
            "domLayout": "autoHeight",
            "animateRows": False,
            # Shift-click a second header to sort by two columns.
            "suppressMultiSort": False,
            "tooltipShowDelay": 400,
            # The grid's own empty message sits under the status line, which already says why
            # nothing matched, so it only points there instead of contradicting it. It is plain
            # text through localeText; dash-ag-grid refuses HTML templates as an XSS risk.
            "localeText": {
                "noRowsToShow": "No rows to show. The line above says why.",
                "noMatchingRows": "No rows to show. The line above says why.",
            },
        },
        className="grid",
        style={"width": "100%"},
    )


def build_controls() -> html.Div:
    """Returns the rescue type choices with the profile line, and the download button with its limits."""
    # Two groups side by side: the rescue type choices on the left, the download on the right.
    return html.Div(
        className="controls",
        children=[
            # Dash 4 gives the choices their own listbox and option roles; the group names them
            # "Rescue type" for screen readers, from the visible label.
            html.Div(
                className="rescue",
                role="group",
                **{"aria-labelledby": "rescue-label"},
                children=[
                    html.Span("Rescue type", id="rescue-label", className="control-label"),
                    dcc.RadioItems(
                        id="rescue-type", options=RESCUE_OPTIONS, value=RESET, className="segmented"
                    ),
                    html.P(id="profile-note", className="profile-note"),
                ],
            ),
            # The download button, the limit stated up front, and a note that is read aloud when it changes.
            html.Div(
                className="export",
                children=[
                    html.Button(
                        "Download CSV",
                        id="export-button",
                        className="button",
                        n_clicks=0,
                        **{"aria-describedby": "export-hint"},
                    ),
                    # The cap is stated before the click, not only reported after the file is saved.
                    html.P(
                        "Up to 1,000 rows, with the table's filters and sort.",
                        id="export-hint",
                        className="hint",
                    ),
                    html.P(id="export-note", className="export-note", **{"aria-live": "polite"}),
                ],
            ),
        ],
    )


def build_results() -> html.Section:
    """Returns the table section: its heading, the Clear filters button, the status line and the grid."""
    return html.Section(
        className="results",
        **{"aria-labelledby": "results-heading"},
        children=[
            html.Div(
                className="section-head",
                children=[
                    html.H2("Matching animals", id="results-heading"),
                    # Shown only while a column filter is set; the rescue type choices never
                    # clear those filters, so without it an empty result had no way back.
                    html.Button(
                        "Clear filters",
                        id="clear-filters",
                        className="button button-quiet",
                        n_clicks=0,
                        hidden=True,
                    ),
                ],
            ),
            html.P(id="status", role="status", className="status", **{"aria-live": "polite"}),
            # assets/grid.js reads these two attributes: the heading that names the table for
            # screen readers, and the filter length grazioso.filters accepts, so a filter box
            # refuses the 51st character instead of the server refusing the whole filter.
            html.Div(
                build_grid(),
                id="grid-frame",
                className="grid-frame",
                **{"data-grid-label": "results-heading", "data-max-text": str(MAX_TEXT)},
            ),
            # The shelter marks names its staff gave with an asterisk; this says so where it shows.
            html.P(
                "* before a name: the animal arrived without one, and shelter staff named it.",
                className="caption grid-note",
            ),
        ],
    )


def build_selection() -> html.Section:
    """Returns the selected-animal panel: the animal's details, then the map of where it was found."""
    return html.Section(
        className="selection",
        **{"aria-labelledby": "selection-heading"},
        children=[
            html.H2("Selected animal", id="selection-heading"),
            # The panel's contents are replaced on every selection, so the announcement for screen
            # readers lives in this separate line, which stays in the page.
            html.P(id="selection-summary", className="visually-hidden", **{"aria-live": "polite"}),
            html.Div(id="selected-animal", className="selected-animal"),
            html.H3("Where it was found"),
            html.P(id="map-caption", className="caption map-caption"),
            dcc.Graph(
                id="location-map",
                figure=map_figure(None),
                # Scroll zoom is off so the mouse wheel and a finger swipe scroll the page
                # instead of being caught by the map.
                config={"displayModeBar": False, "scrollZoom": False},
                className="map",
            ),
        ],
    )


def build_context() -> html.Div:
    """Returns the breed chart and the outcome counts, which describe the whole view."""
    return html.Div(
        className="context",
        children=[
            html.Section(
                className="panel",
                **{"aria-labelledby": "breeds-heading"},
                children=[
                    html.H2("Breeds in this view", id="breeds-heading"),
                    html.P(id="breed-caption", className="caption"),
                    # The chart is drawn for the eye; the same counts are in the table after it,
                    # which only screen readers reach.
                    html.Div(
                        dcc.Graph(id="breed-chart", config={"displayModeBar": False}),
                        **{"aria-hidden": "true"},
                    ),
                    # Says which bar is the selected animal's breed, or that it is not charted.
                    html.P(id="breed-highlight", className="caption breed-note"),
                    html.Div(id="breed-table", className="visually-hidden"),
                ],
            ),
            html.Section(
                className="panel",
                **{"aria-labelledby": "outcomes-heading"},
                children=[
                    html.H2("Outcomes", id="outcomes-heading"),
                    html.P("How each animal in this view left the shelter.", className="caption"),
                    html.Div(id="outcomes"),
                ],
            ),
        ],
    )


def build_layout() -> html.Div:
    """Returns the whole page as Dash components."""
    return html.Div(
        className="page",
        children=[
            html.Header(
                className="site-header",
                children=[
                    # The emblem is decorative: the title next to it already names the client.
                    html.Img(src="/assets/grazioso-mark.png", alt="", className="logo"),
                    html.Div(
                        [
                            html.H1("Grazioso Salvare"),
                            html.P("Search and rescue candidate finder", className="subtitle"),
                        ]
                    ),
                ],
            ),
            html.Main(
                children=[
                    build_controls(),
                    dcc.Download(id="download"),
                    # The grid's current filters and sort, and markers the client-side callbacks
                    # write after telling the grid to reload or to clear its filters.
                    dcc.Store(id="grid-query", data={"filterModel": {}, "sortModel": []}),
                    dcc.Store(id="grid-reloaded"),
                    dcc.Store(id="filters-cleared"),
                    # The breed counts behind the chart, so a new selection can recolor it
                    # without asking the database again.
                    dcc.Store(id="breed-data"),
                    html.Div(className="workspace", children=[build_results(), build_selection()]),
                    build_context(),
                ]
            ),
            html.Footer(
                className="site-footer",
                children=[
                    html.P(
                        "Built by Michael Soto for CS 499 Computer Science Capstone. "
                        "Data: Austin Animal Center outcomes, read through a read-only database account."
                    )
                ],
            ),
        ],
    )
