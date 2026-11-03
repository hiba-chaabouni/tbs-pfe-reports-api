"""SQLite database: connection, schema, seed data and reset.

Plain sqlite3 (no ORM), so every SQL statement is visible here and in app.py.
Values are ALWAYS passed as ? placeholders, never put into the SQL with string
formatting: sqlite3 sends them separately, so they can't change the query (no SQL injection).

Command line:
    python db.py           create the database if needed and show tables + row counts
    python db.py --reset   drop all tables, recreate them and re-insert the seed data
"""
import os
import sqlite3
import sys
from contextlib import contextmanager

from flask import g

import data
from config import DB_PATH

# ---------------------------------------------------------------------------
# SCHEMA
# The CHECK lists must stay in sync with LEVELS in config.py.
# ON DELETE RESTRICT: SQLite refuses to delete a student who still has reports.
# ---------------------------------------------------------------------------
SCHEMA = """
CREATE TABLE IF NOT EXISTS students (
    student_id   TEXT    PRIMARY KEY,
    first_name   TEXT    NOT NULL,
    last_name    TEXT    NOT NULL,
    double_major INTEGER NOT NULL CHECK (double_major IN (0, 1)),
    level        TEXT    NOT NULL CHECK (level IN ('freshman', 'sophomore', 'junior', 'senior'))
);

CREATE TABLE IF NOT EXISTS reports (
    report_id     TEXT PRIMARY KEY,
    student_id    TEXT NOT NULL REFERENCES students(student_id) ON DELETE RESTRICT,
    major         TEXT NOT NULL,
    title         TEXT NOT NULL,
    type          TEXT NOT NULL,
    key_feature_1 TEXT NOT NULL,
    key_feature_2 TEXT NOT NULL,
    key_feature_3 TEXT NOT NULL,
    date          TEXT NOT NULL
);

-- Speeds up "all reports of this student" (used by the relationship rule and nesting).
CREATE INDEX IF NOT EXISTS idx_reports_student_id ON reports(student_id);

CREATE TABLE IF NOT EXISTS users (
    username      TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL
);
"""

# Children before parents: reports reference students.
DROP_SCHEMA = """
DROP TABLE IF EXISTS reports;
DROP TABLE IF EXISTS students;
DROP TABLE IF EXISTS users;
"""

STUDENT_COLUMNS = ["student_id", "first_name", "last_name", "double_major", "level"]
REPORT_COLUMNS = ["report_id", "student_id", "major", "title", "type",
                  "key_feature_1", "key_feature_2", "key_feature_3", "date"]


class Database:
    """Holds ONE connection to the SQLite file.

    Creating it opens the connection (sqlite3 creates the .db file if missing),
    turns on foreign keys and creates the tables if they don't exist yet.
    """

    def __init__(self, path=DB_PATH):
        self.path = path
        folder = os.path.dirname(path)
        if folder:
            os.makedirs(folder, exist_ok=True)

        self.conn = sqlite3.connect(path, timeout=10)
        self.conn.row_factory = sqlite3.Row   # rows behave like dicts: row["title"]
        # OFF by default in SQLite, and it is a per-connection setting.
        self.conn.execute("PRAGMA foreign_keys = ON")
        self._create_schema()

    # -- schema --------------------------------------------------------------
    def _table_count(self):
        return self.fetch_one(
            "SELECT COUNT(*) AS n FROM sqlite_master WHERE type = 'table' "
            "AND name IN ('students', 'reports', 'users')")["n"]

    def _create_schema(self):
        """Create the tables if missing. Seed them only when they are brand new.

        Usual case (every request): the 3 tables exist -> nothing to do.
        Otherwise BEGIN IMMEDIATE locks the file for writing, so if two processes
        start at the same moment, only one of them creates and seeds the tables.
        """
        if self._table_count() == 3:
            return
        with self.transaction():
            is_new = self._table_count() == 0
            for statement in SCHEMA.split(";"):
                if statement.strip():
                    self.conn.execute(statement)
            if is_new:
                self._seed()

    def _seed(self):
        """Insert the rows from data.py (8 students, 9 reports, 2 users)."""
        self.conn.executemany(
            "INSERT INTO students (student_id, first_name, last_name, double_major, level) "
            "VALUES (?, ?, ?, ?, ?)",
            [[s[c] for c in STUDENT_COLUMNS] for s in data.students])
        self.conn.executemany(
            "INSERT INTO reports (report_id, student_id, major, title, type, "
            "key_feature_1, key_feature_2, key_feature_3, date) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [[r[c] for c in REPORT_COLUMNS] for r in data.reports])
        self.conn.executemany(
            "INSERT INTO users (username, password_hash) VALUES (?, ?)",
            [[u["username"], u["password_hash"]] for u in data.users])

    def reset(self):
        """Drop every table, recreate them and re-insert the seed data."""
        self.conn.executescript(DROP_SCHEMA)   # executescript commits first
        self._create_schema()

    # -- small helpers used by the routes ------------------------------------
    def fetch_all(self, sql, params=()):
        """List of rows as plain dicts."""
        return [dict(row) for row in self.conn.execute(sql, params).fetchall()]

    def fetch_one(self, sql, params=()):
        """One row as a dict, or None."""
        row = self.conn.execute(sql, params).fetchone()
        return dict(row) if row is not None else None

    def execute(self, sql, params=()):
        """INSERT / UPDATE / DELETE. Returns the number of rows changed.
        Inside db.transaction() it is committed with the rest; otherwise straight away."""
        if self.conn.in_transaction:
            return self.conn.execute(sql, params).rowcount
        with self.conn:   # commits on success, rolls back on error
            return self.conn.execute(sql, params).rowcount

    @contextmanager
    def transaction(self):
        """All-or-nothing block:  with db.transaction(): ...checks... ...writes...

        BEGIN IMMEDIATE takes the write lock at the start, so no other request can
        write between our checks (e.g. the relationship rule) and our INSERT.
        Any exception (including an ApiError 404/409/422) -> ROLLBACK, nothing saved.
        """
        self.conn.execute("BEGIN IMMEDIATE")
        try:
            yield self
            self.conn.commit()
        except BaseException:
            self.conn.rollback()
            raise

    def close(self):
        self.conn.close()


# ---------------------------------------------------------------------------
# Flask integration: one connection per request.
# A sqlite3 connection must not be shared between threads (gunicorn runs 4),
# so each request opens its own in `g` and it is closed when the request ends.
# ---------------------------------------------------------------------------
def get_db():
    if "db" not in g:
        g.db = Database()
    return g.db


def close_db(exception=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_app(app):
    app.teardown_appcontext(close_db)


# ---------------------------------------------------------------------------
# Command line
# ---------------------------------------------------------------------------
def print_summary(db):
    print(f"Database file: {db.path}")
    counts = db.fetch_one(
        "SELECT (SELECT COUNT(*) FROM students) AS students, "
        "(SELECT COUNT(*) FROM reports) AS reports, "
        "(SELECT COUNT(*) FROM users) AS users")
    for table, count in counts.items():
        print(f"  {table:<10} {count} rows")
    print(f"  foreign_keys = {db.fetch_one('PRAGMA foreign_keys')['foreign_keys']}")


if __name__ == "__main__":
    database = Database()
    if "--reset" in sys.argv[1:]:
        database.reset()
        print("Database reset: tables dropped, recreated and seeded.")
    print_summary(database)
    database.close()
