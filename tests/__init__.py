"""Test package for the Grazioso Salvare data layer and dashboard.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.0.0
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Make tests/ a package, so test modules can import the shared helpers in conftest.py by name.

Decision:
    A package instead of sys.path changes inside the tests, which keeps imports explicit and lets
    Ruff check them like any other import.
"""
