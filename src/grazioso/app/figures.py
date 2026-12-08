"""The breed chart and the location map, drawn with Plotly from the views' plain data.

Programmer: Michael Soto
Date: November 26, 2026
Version: 2.5.3
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Show which breeds make up the current view and where the selected animal was found, in
    forms staff can read at a glance, without letting text stored in the database become markup.

Decision:
    CS 340 drew a pie chart with up to ten slices, where slices of 4% and 5% cannot be told
    apart. A horizontal bar chart sorted largest first compares lengths on one baseline, fits
    long breed names on the left, and labels each bar with its count. One series needs one
    color and no legend; the panel heading names it. The bar color, #2a78d6, passes the dataviz
    palette checks against the white surface (3:1 or better). The map uses Plotly's built-in
    MapLibre map with OpenStreetMap tiles instead of dash-leaflet, which would have added
    fourteen packages to audit for one marker. The marker is the page's selection crimson, not the
    chart's data blue, because it shows the animal chosen in the table.

    Plotly reads a small set of HTML tags, links included, in hover text and axis labels. Names
    and breeds come from the database, so version 2.5.2 escapes them first (found in a security
    review of version 2.5.1): a name saved as <a href=...> now shows as those characters, not as
    a link. Plotly turns &lt; and &amp; back into the characters themselves when it draws.
"""

from __future__ import annotations

import html
from typing import Any

import plotly.graph_objects as go

# The chart's blue for data, and the page's text, muted text and gridline colors.
DATA_COLOR = "#2a78d6"
# The same crimson as --brand in style.css, the color the page keeps for what staff selected.
SELECTED_COLOR = "#c9134b"
INK = "#1d1d1f"
MUTED = "#5f5f66"
GRID = "#e8e6e1"
FONT = "Segoe UI, system-ui, -apple-system, Roboto, Helvetica Neue, Arial, sans-serif"
AUSTIN = {"lat": 30.4, "lon": -97.6}  # where the map rests until an animal is selected


def _base_layout(height: int) -> dict[str, Any]:
    """Shared layout: system font, no title, tight margins, transparent background."""
    return {
        "height": height,
        "margin": {"l": 8, "r": 40, "t": 8, "b": 28},
        "font": {"family": FONT, "size": 13, "color": INK},
        "paper_bgcolor": "rgba(0,0,0,0)",
        "plot_bgcolor": "rgba(0,0,0,0)",
        "hoverlabel": {"font": {"family": FONT, "size": 13}, "bgcolor": "#ffffff", "bordercolor": GRID},
        "showlegend": False,
    }


def as_text(value: object) -> str:
    """Escapes <, > and & so Plotly draws a database value as text and never reads it as a tag."""
    return html.escape(str(value), quote=False)


def breed_figure(breeds: list[dict[str, Any]]) -> go.Figure:
    """Draws the top breeds as horizontal bars, largest at the top, each labeled with its count."""
    # Escape every breed name before it reaches Plotly, then pair it with its count.
    names = [as_text(row["breed"]) for row in breeds]
    counts = [row["animals"] for row in breeds]
    figure = go.Figure(
        go.Bar(
            x=counts,
            y=names,
            orientation="h",
            marker={"color": DATA_COLOR, "cornerradius": 4},
            # The count is printed just past the end of each bar, so no one has to read the axis.
            text=[f"{count:,}" for count in counts],
            textposition="outside",
            cliponaxis=False,
            textfont={"color": INK},
            hovertemplate="%{y}<br>%{x:,} animals<extra></extra>",
        )
    )
    # The chart grows 34 pixels per bar, so long lists are never squeezed.
    figure.update_layout(**_base_layout(max(160, 34 * len(names) + 40)), bargap=0.35)
    figure.update_xaxes(
        showgrid=True, gridcolor=GRID, zeroline=False, tickfont={"color": MUTED}, rangemode="tozero"
    )
    # Reverse the breed axis so the largest breed, which comes first in the data, sits at the top.
    figure.update_yaxes(
        autorange="reversed", automargin=True, ticks="", tickfont={"color": INK}, ticklabelstandoff=8
    )
    return figure


def map_figure(row: dict[str, Any] | None) -> go.Figure:
    """Places the selected animal on a street map, centered on it; with no row, shows Austin.

    The figure always holds a map trace, empty when there is no row, because Plotly draws a map
    only for a map trace; without one it falls back to empty chart axes.
    """
    # Start from the empty map of Austin at city zoom.
    lat: list[float] = []
    lon: list[float] = []
    text: list[str] = []
    center, zoom = AUSTIN, 9
    # With a selected animal that has both coordinates, mark it and zoom in on it.
    if (
        row
        and isinstance(row.get("location_lat"), (int, float))
        and isinstance(row.get("location_long"), (int, float))
    ):
        name = as_text(row.get("name") or "No name on file")
        breed = as_text(row.get("breed", ""))
        lat, lon = [row["location_lat"]], [row["location_long"]]
        # The hover label shows the escaped name, breed and record number.
        text = [f"<b>{name}</b><br>{breed}<br>Record {as_text(row.get('rec_num', ''))}"]
        center, zoom = {"lat": row["location_lat"], "lon": row["location_long"]}, 11
    # One crimson marker, the selection color used everywhere on the page.
    figure = go.Figure(
        go.Scattermap(
            lat=lat,
            lon=lon,
            mode="markers",
            marker={"size": 18, "color": SELECTED_COLOR},
            text=text,
            hovertemplate="%{text}<extra></extra>",
        )
    )
    # OpenStreetMap tiles need no access key; the map fills its panel with no margins.
    figure.update_layout(
        **_base_layout(300), map={"style": "open-street-map", "center": center, "zoom": zoom}
    )
    figure.update_layout(margin={"l": 0, "r": 0, "t": 0, "b": 0})
    return figure
