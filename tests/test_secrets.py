"""Fails if any file in the repository holds a password or a credentialed connection string (D8).

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.5.3
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    The CS 340 notebook sat in a public repository for nearly three months with the lab password
    in it (finding D8, CWE-798). This test makes that mistake fail CI the moment it is committed,
    instead of waiting for a code review to find it.

Decision:
    A small pattern scan in the test suite instead of a separate secret-scanning service, so it
    runs on every laptop and every pull request with no account or token. It looks for three
    things: a password assigned a quoted literal, a mongodb:// address with a user and password
    in it, and the old lab password itself, which original/ must now hold only as REDACTED. This
    file keeps only the SHA-256 digest of that password (version 2.5.3). Before, it built the
    password from two pieces in plain view, which anyone reading the file could join. Now every
    word of every file is hashed and compared with the digest, so the password is still caught
    without being written here. The scanner is run on a planted sample first, with a made-up
    password and its digest, so it cannot pass by matching nothing.
"""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKIP = {".git", ".venv", "__pycache__", ".pytest_cache", ".ruff_cache", "build"}
TEXT_SUFFIXES = {
    ".py",
    ".md",
    ".toml",
    ".yml",
    ".yaml",
    ".cfg",
    ".ps1",
    ".txt",
    ".ipynb",
    ".json",
    ".example",
}
# The SHA-256 digest of the old CS 340 lab password. A digest can confirm a match, but the
# password cannot be read back out of it, so this file no longer holds the password in any form.
LAB_PASSWORD_SHA256 = "c1e7dd47050d26599b0f1d019ceea8a5c67e743b0f24781325343794d3ca458b"
KNOWN_PASSWORDS = {"CS 340 lab password": LAB_PASSWORD_SHA256}
# A word is a run of letters and digits, so a password in quotes, after "=", or between ":" and
# "@" in a connection string is a word of its own. One joined to other letters or digits is not;
# the two patterns below still catch it in a password assignment or a connection string.
WORD = re.compile(r"[A-Za-z0-9]+")
# A made-up value for the planted sample. It was never a real password anywhere.
PLANTED_VALUE = "Tidewater4417"
PATTERNS = {
    "password literal": re.compile(
        r"""(?i)\b(?:password|passwd|pwd)\s*[:=]\s*["'](?!REDACTED)[^"'\s{}%]{4,}["']"""
    ),
    # The documentation placeholders "user:pass" and "username:password" are not credentials;
    # the CS 340 module quotes the first one in a comment about authSource.
    "credentialed URI": re.compile(
        r"mongodb(?:\+srv)?://(?!user:pass@|username:password@)[^\s/:@'\"{%]+:[^\s@'\"{%]+@"
    ),
}


def sha256(text: str) -> str:
    """Returns the SHA-256 digest of `text` as 64 hexadecimal characters."""
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def scan(text: str, known: Mapping[str, str] | None = None) -> list[str]:
    """Returns the name of every pattern found in `text`, then of every known password in it.

    `known` maps a name to a password's SHA-256 digest and defaults to KNOWN_PASSWORDS. Each
    distinct word is hashed once, so the cost is O(n) in the length of the text.
    """
    known = KNOWN_PASSWORDS if known is None else known
    found = [name for name, pattern in PATTERNS.items() if pattern.search(text)]
    digests = {sha256(word) for word in set(WORD.findall(text))}
    return found + [name for name, digest in known.items() if digest in digests]


def tracked_text_files() -> list[Path]:
    """Lists the text files a commit could contain, original/ included, .env and caches excluded."""
    return sorted(
        path
        for path in ROOT.rglob("*")
        if path.is_file()
        and (path.suffix in TEXT_SUFFIXES or path.name in {".gitignore", ".env.example"})
        and not SKIP.intersection(path.relative_to(ROOT).parts)
        and ".egg-info" not in path.as_posix()
    )


def test_scanner_finds_each_kind_of_secret():
    """A planted sample with all three kinds is caught, so a clean result means something.

    The third kind is checked the way the real lab password is, by its digest, but with a
    made-up value, so the real password never has to appear in this file.
    """
    sample = (
        'password = "' + "hunter" + '22"\n'
        "uri = 'mongodb://aacuser:" + "s3cret" + "@localhost:27017'\n"
        "old = '" + PLANTED_VALUE + "'\n"
    )
    known = {"planted password": sha256(PLANTED_VALUE)}
    assert scan(sample, known) == ["password literal", "credentialed URI", "planted password"]


def test_digest_check_finds_a_password_wherever_it_stands():
    """The digest check finds a known password in quotes, after "=", in a URI and in Markdown."""
    known = {"planted password": sha256(PLANTED_VALUE)}
    for line in ("'{}'", "pwd={}", "mongodb://u:{}@host", "**{}**", "{}"):
        assert "planted password" in scan(line.format(PLANTED_VALUE), known), line
    assert scan("Tidewater44170 and tidewater4417", known) == []


def test_lab_password_is_kept_only_as_a_digest():
    """The lab password is listed only as a 64-character SHA-256 digest, never as text."""
    assert re.fullmatch(r"[0-9a-f]{64}", LAB_PASSWORD_SHA256)
    assert KNOWN_PASSWORDS == {"CS 340 lab password": LAB_PASSWORD_SHA256}


def test_placeholders_and_code_are_not_flagged():
    """Format strings, documentation placeholders, empty .env examples and the redaction marker pass."""
    allowed = (
        'f"mongodb://{user}:{password}@{settings.host}"\n'
        "# 'mongodb://user:pass@host:port/aac' would authenticate against aac\n"
        "'mongodb://%s:%s@%s:%d' % (username, password, host, port)\n"
        "GRAZIOSO_APP_PASSWORD=\n"
        'password = "REDACTED"\n'
    )
    assert scan(allowed) == []


def test_no_file_in_the_repository_holds_a_secret():
    """Every text file, original/ included, is free of passwords and credentialed URIs."""
    files = tracked_text_files()
    assert len(files) > 20
    found = {path.relative_to(ROOT).as_posix(): scan(path.read_text(encoding="utf-8")) for path in files}
    leaks = {name: kinds for name, kinds in found.items() if kinds}
    assert not leaks, f"secrets found: {leaks}"


def test_env_file_is_ignored_by_git():
    """.env holds the generated passwords, so .gitignore must exclude it and keep the example."""
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert ".env" in ignored
    assert "!.env.example" in ignored
