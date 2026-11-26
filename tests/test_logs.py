"""Tests for the log filter that keeps passwords and credentialed URIs out of every log line (D5, D8).

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.0.0
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Prove that moving from print() to logging did not create a new place for a password to leak.

Decision:
    The filter is exercised on real LogRecord objects, including one carrying an exception, which
    is how a driver error quoting its URI would arrive.
"""

from __future__ import annotations

import logging
import sys

from grazioso.logs import MASK, RedactSecrets, mask_secrets, register_secret


def make_record(message: str, *args: object, exc_info=None) -> logging.LogRecord:
    """Builds a log record the way logger.error() would, without sending it anywhere."""
    return logging.LogRecord("grazioso.test", logging.ERROR, __file__, 1, message, args, exc_info)


def test_uri_credentials_are_masked():
    """The user name and password inside a mongodb:// address are replaced, the host is kept."""
    masked = mask_secrets("could not reach mongodb://grazioso_app:abc%40def@127.0.0.1:27018/")
    assert masked == f"could not reach mongodb://{MASK}@127.0.0.1:27018/"


def test_registered_password_is_masked_in_message_and_arguments():
    """A password passed as a log argument is masked after the message is rendered."""
    register_secret("Sample-Secret-4821")
    record = make_record("login failed for %s with %s", "grazioso_app", "Sample-Secret-4821")
    RedactSecrets().filter(record)
    assert record.getMessage() == f"login failed for grazioso_app with {MASK}"


def test_password_inside_an_exception_is_masked():
    """A traceback that quotes a password is masked too, since tracebacks are logged with errors."""
    register_secret("Traceback-Secret-7730")
    try:
        raise RuntimeError("bad login Traceback-Secret-7730")
    except RuntimeError:
        record = make_record("connect failed", exc_info=sys.exc_info())
    RedactSecrets().filter(record)
    assert "Traceback-Secret-7730" not in record.exc_text
    assert MASK in record.exc_text


def test_short_values_are_not_registered():
    """Masking every short string would wreck messages without protecting a real password."""
    register_secret("ab")
    assert mask_secrets("ab cd") == "ab cd"
