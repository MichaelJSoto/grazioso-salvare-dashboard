"""Logging setup with a filter that keeps passwords and connection strings out of every log line.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.0.0
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Replace the CS 340 print() calls with the logging module (finding D5), so failures are
    recorded with a time, a level and a source, and can be sent to a file or a log service.

Decision:
    A logging.Filter masks secrets on the way out instead of trusting every caller to remember.
    Driver errors sometimes quote the URI they were given, and a URI holds the password, so the
    filter removes the user name and password from any mongodb:// address and also masks every
    password the settings module has registered. Masking at the handler covers messages from
    PyMongo itself, not only from this package.
"""

from __future__ import annotations

import logging
import re

MASK = "***"
_URI_CREDENTIALS = re.compile(r"(mongodb(?:\+srv)?://)[^@/\s]+@")
_secrets: set[str] = set()


def register_secret(value: str) -> None:
    """Adds a password to the set of strings the filter masks.

    Values shorter than four characters are ignored: masking every "a" or "1" in a log would
    destroy the message without protecting anything real.
    """
    if value and len(value) >= 4:
        _secrets.add(value)


def mask_secrets(text: str) -> str:
    """Returns `text` with URI credentials and every registered password replaced by ***.

    Longer secrets are replaced first, so one password that contains another is fully masked.
    Cost is O(s * n) for s registered secrets and a message of length n.
    """
    masked = _URI_CREDENTIALS.sub(rf"\g<1>{MASK}@", text)
    for secret in sorted(_secrets, key=len, reverse=True):
        masked = masked.replace(secret, MASK)
    return masked


class RedactSecrets(logging.Filter):
    """Masks secrets in each record before any handler formats or writes it."""

    def filter(self, record: logging.LogRecord) -> bool:
        """Rewrites the record's message in place and always lets it through.

        The message is rendered once with its arguments and the arguments are cleared, so a
        password passed as an argument cannot reappear when a handler formats the record again.
        """
        record.msg = mask_secrets(record.getMessage())
        record.args = None
        if record.exc_info and not record.exc_text:
            record.exc_text = logging.Formatter().formatException(record.exc_info)
        if record.exc_text:
            record.exc_text = mask_secrets(record.exc_text)
        return True


def configure_logging(level: int | str = logging.INFO) -> None:
    """Sends log records to standard error with the time, level and module, secrets masked.

    Calling it twice does not add a second handler, so a test or a restart cannot double every
    line.
    """
    root = logging.getLogger()
    root.setLevel(level)
    for handler in root.handlers:
        if any(isinstance(f, RedactSecrets) for f in handler.filters):
            return
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
    handler.addFilter(RedactSecrets())
    root.addHandler(handler)
