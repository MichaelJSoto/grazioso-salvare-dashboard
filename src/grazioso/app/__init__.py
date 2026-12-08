"""The standalone Grazioso Salvare dashboard: builds the Dash app with its page, callbacks and headers.

Programmer: Michael Soto
Date: November 26, 2026
Version: 2.5.3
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

    Every request must also be addressed to this machine by name (version 2.5.2, found in a
    security review of 2.5.1). Binding to 127.0.0.1 stops other computers from connecting, but
    not DNS rebinding: a hostile web page can point its own host name at 127.0.0.1 and have the
    visitor's browser read the dashboard. Such a request still carries the hostile name in its
    Host header, so anything not on the allowlist (127.0.0.1, localhost and [::1] by default, or
    GRAZIOSO_ALLOWED_HOSTS behind a real web server) is answered with 400 before any callback
    runs.
"""

from __future__ import annotations

import os
from pathlib import Path

from dash import Dash
from flask import Response, request

from grazioso.app.callbacks import ShelterProvider, register_callbacks
from grazioso.app.layout import build_layout

# The stylesheet, scripts and icon Dash serves from the assets folder.
ASSETS = Path(__file__).resolve().parent / "assets"
TITLE = "Grazioso Salvare Rescue Finder"
# The page shell Dash fills in: the {%...%} markers are where Dash puts its own tags. It adds the
# lang attribute for screen readers and the favicon.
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
# Sent with every response: no content-type guessing, no framing by other sites, and only the
# origin as the referrer.
SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": "frame-ancestors 'none'",
    "Referrer-Policy": "strict-origin-when-cross-origin",
}
DEFAULT_HOSTS = "127.0.0.1,localhost,[::1]"  # this machine's own names


def allowed_hosts() -> frozenset[str]:
    """Returns the host names the dashboard answers to, from GRAZIOSO_ALLOWED_HOSTS or the default."""
    # A comma-separated list, compared in lower case, with blank entries ignored.
    names = os.environ.get("GRAZIOSO_ALLOWED_HOSTS", DEFAULT_HOSTS)
    return frozenset(name.strip().lower() for name in names.split(",") if name.strip())


def host_name(host: str) -> str:
    """Returns the Host header without its port ("localhost:8050" gives "localhost"); IPv6 keeps brackets."""
    host = host.strip().lower()
    # An IPv6 address is written in brackets and contains colons, so cut after the closing bracket.
    if host.startswith("["):
        return host[: host.find("]") + 1]
    return host.split(":", 1)[0]


def create_app(provider: ShelterProvider | None = None) -> Dash:
    """Builds the dashboard; `provider` supplies the database connection (the real one by default)."""
    # The Dash app: page title, no "Updating..." title flicker, our assets and page shell, and a
    # viewport tag so phones lay the page out at their own width.
    app = Dash(
        __name__,
        title=TITLE,
        update_title=None,
        assets_folder=str(ASSETS),
        index_string=INDEX,
        meta_tags=[{"name": "viewport", "content": "width=device-width, initial-scale=1"}],
    )
    # The page, the callbacks behind it, and the host allowlist read once at start-up.
    app.layout = build_layout()
    register_callbacks(app, provider or ShelterProvider())
    trusted = allowed_hosts()

    @app.server.before_request
    def refuse_other_hosts():
        """Answers 400 to a request addressed to any name but an allowed one, which stops DNS rebinding."""
        if host_name(request.host) not in trusted:
            return Response("Unknown host.", status=400, mimetype="text/plain")
        return None

    @app.server.after_request
    def add_security_headers(response):
        """Adds the security headers to every response the dashboard sends."""
        # setdefault keeps any header a response already set for itself.
        for name, value in SECURITY_HEADERS.items():
            response.headers.setdefault(name, value)
        return response

    return app
