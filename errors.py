"""One JSON error format for the whole API:

    {"error": "<short name>", "message": "<clear explanation>", "status": <code>}
"""
import sqlite3

from flask import jsonify
from werkzeug.exceptions import HTTPException


class ApiError(Exception):
    """Raise this anywhere in the code to stop and return a JSON error."""

    def __init__(self, status, error, message):
        super().__init__(message)
        self.status = status
        self.error = error
        self.message = message


def error_response(status, error, message):
    body = {"error": error, "message": message, "status": status}
    return jsonify(body), status


def register_error_handlers(app):
    # Our own errors (raised with ApiError).
    @app.errorhandler(ApiError)
    def handle_api_error(e):
        return error_response(e.status, e.error, e.message)

    # Flask/Werkzeug errors: unknown route (404), wrong method (405), etc.
    @app.errorhandler(HTTPException)
    def handle_http_error(e):
        messages = {
            404: "The requested URL does not exist on this API.",
            405: "This HTTP method is not allowed on this URL.",
        }
        return error_response(e.code, e.name, messages.get(e.code, e.description))

    # Safety net for the database constraints (PRIMARY KEY, FOREIGN KEY, CHECK).
    # The routes check these first to give precise messages, so this should only
    # fire in rare cases - but a constraint violation is never a 500.
    @app.errorhandler(sqlite3.IntegrityError)
    def handle_integrity_error(e):
        app.logger.warning("Database constraint failed: %s", e)
        text = str(e)
        if text.startswith("UNIQUE"):
            message = "A record with this id already exists."
        elif text.startswith("FOREIGN KEY"):
            message = ("This change breaks a link between a report and its student "
                       "(the student does not exist, or still has reports).")
        else:
            message = "This change is not allowed by the database rules."
        return error_response(409, "Conflict", message)

    # Another program (e.g. DB Browser with unsaved changes) holds the write lock for
    # longer than the 10-second wait: temporary, so 503 and not a crash.
    @app.errorhandler(sqlite3.OperationalError)
    def handle_operational_error(e):
        if "locked" not in str(e):
            return handle_unexpected_error(e)
        app.logger.warning("Database busy: %s", e)
        return error_response(503, "Service Unavailable",
                              "The database is busy (locked by another program). "
                              "Please try again in a few seconds.")

    # Anything unexpected: generic 500, never a stack trace.
    @app.errorhandler(Exception)
    def handle_unexpected_error(e):
        app.logger.exception("Unhandled error")  # full details stay in the server console
        return error_response(500, "Internal Server Error",
                              "Something went wrong on the server. Please try again later.")
