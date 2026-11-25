# About the files in this folder

These are the CS 340 Client/Server Development Project Two files as submitted in August 2026: the
`CRUD_Python_Module.py` middleware, the `ProjectTwoDashboard.ipynb` Jupyter dashboard, the
`test_dashboard.py` harness, both README files, the Grazioso Salvare logo and the five screenshots.
They are the starting point for the CS 499 database enhancement and are kept so the before and
after can be compared line by line.

## One change: the lab password

The CS 340 project asked for the database user name and password to be typed into the notebook,
and the CS 499 code review logged that as finding D8 (CWE-798, hard-coded credentials). The
password also appeared in two troubleshooting examples in `ProjectTwo-README.md`.

All three copies of the password were replaced with the word `REDACTED`:

| File | Where |
|---|---|
| `ProjectTwoDashboard.ipynb` | the `password = "..."` line in the model section |
| `ProjectTwo-README.md` | the mongosh command in the troubleshooting list |
| `ProjectTwo-README.md` | the `AnimalShelter(...)` example in the usage section |

Every other byte of every file is unchanged, including the comments that explain why the password
was hard-coded for the classroom. The enhanced application never stores a password in code: it
reads each database account from environment variables, as described in the main README.
