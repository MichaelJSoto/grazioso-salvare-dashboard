"""Grazioso Salvare's secured MongoDB data layer and rescue candidate dashboard.

Programmer: Michael Soto
Date: November 25, 2026
Version: 2.1.0
Course: CS 499 Computer Science Capstone, Enhancement Three (databases)

Intent:
    Rebuild the CS 340 Project Two data layer as a package that keeps passwords out of the code,
    reports database failures as failures, and can be tested against a real MongoDB server.

Decision:
    One package with one module per job (settings, errors, logging, data access, administration)
    replaces the single CRUD_Python_Module.py file, so each security control can be read, tested
    and reviewed on its own. The original files are kept unchanged in original/ for comparison.
"""

__version__ = "2.1.0"
