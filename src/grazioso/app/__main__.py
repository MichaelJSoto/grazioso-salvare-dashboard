"""Starts the dashboard: `python -m grazioso.app`, then open http://127.0.0.1:8050 in a browser.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.5.0
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    One command that starts the dashboard for shelter staff, replacing the notebook cell that
    called app.run_server(mode='jupyterlab') (finding D2).

Decision:
    The server listens on 127.0.0.1 only and runs with Dash's debug mode off, because debug mode
    shows stack traces and a code reloader to anyone who can reach the page. The port can be
    changed with GRAZIOSO_DASH_PORT. Publishing it on a network belongs behind a proper web server
    with TLS and a login, which the README describes.
"""

from __future__ import annotations

import os
import sys

from grazioso.app import create_app
from grazioso.config import load_env_file
from grazioso.logs import configure_logging


def main() -> int:
    """Loads the settings, builds the app and serves it until stopped with Ctrl+C."""
    configure_logging()
    load_env_file()
    port = int(os.environ.get("GRAZIOSO_DASH_PORT", "8050"))
    create_app().run(host="127.0.0.1", port=port, debug=False)
    return 0


if __name__ == "__main__":
    sys.exit(main())
