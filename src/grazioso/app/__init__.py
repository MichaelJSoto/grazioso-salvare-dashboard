"""The standalone Grazioso Salvare dashboard: builds the Dash app with its page, callbacks and headers.

Programmer: Michael Soto
Date: November 26, 2026
Version: 2.5.0
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Replace the CS 340 notebook, which needed the deprecated jupyter_dash package and ran only
    inside Jupyter (finding D2), with a web app that starts from one command.

Decision:
    An application factory, create_app(), so tests can build the app with their own database
    provider and the command line can build it with the real one. The page template is written
    out here instead of using Dash's default, so the page has a language, a title and the
    Grazioso favicon instead of Dash's. Security headers are added to every response: nosniff
    stops a browser from guessing content types, a frame-ancestors policy and X-Frame-Options stop
    another site from framing the dashboard to trick a click, and strict-origin-when-cross-origin
    sends other sites only the dashboard's origin, never a page path. The first version sent no
    referrer at all, and OpenStreetMap's tile servers refused every map tile with 403, because
    their tile usage policy requires one; the origin alone satisfies the policy and reveals
    nothing about what a user was looking at.
"""

from __future__ import annotations

from pathlib import Path

from dash import Dash

from grazioso.app.callbacks import ShelterProvider, register_callbacks
from grazioso.app.layout import build_layout

ASSETS = Path(__file__).resolve().parent / "assets"
TITLE = "Grazioso Salvare Rescue Finder"
INDEX = """<!DOCTYPE html>
<html lang="en">
    <head>
        {%metas%}
        <title>{%title%}</title>
        <link rel="icon" type="image/png" href="/assets/grazioso-mark.png">
        {%css%}
    </head>
    <body>
        {%app_entry%}
        <footer>
            {%config%}
            {%scripts%}
            {%renderer%}
        </footer>
    </body>
</html>
"""
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "frame-ancestors 'none'",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}


def create_app(provider: ShelterProvider | None = None) -> Dash:
    """Builds the dashboard; `provider` supplies the database connection (the real one by default)."""
    app = Dash(
        __name__,
        title=TITLE,
        update_title=None,
        assets_folder=str(ASSETS),
        index_string=INDEX,
        meta_tags=[{"name": "viewport", "content": "width=device-width, initial-scale=1"}],
    )
    app.layout = build_layout()
    register_callbacks(app, provider or ShelterProvider())

    @app.server.after_request
    def add_security_headers(response):
        """Adds the security headers to every response the dashboard sends."""
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        return response

    return app
