from flask import Flask, g, jsonify, request

from auth import (check_credentials, create_token_pair, decode_token,
                  get_bearer_token, revoke, token_required)
from config import (DEBUG, ENABLE_ERROR_DEMO_ROUTE, MAJORS, REPORT_REQUIRED_FIELDS,
                    REPORT_TYPES, STUDENT_REQUIRED_FIELDS)
from db import Database, get_db, init_app
from errors import ApiError, register_error_handlers
from validators import (check_choice, check_double_major_change, check_relationship_rule,
                        get_json_body, get_put_body, reject_unknown_fields, require_fields,
                        validate_report, validate_student)

app = Flask(__name__)
app.json.sort_keys = False  # keep fields in the order we define them
register_error_handlers(app)
init_app(app)               # one database connection per request, closed at the end

# Create the database file + tables (+ seed) at startup, so a problem shows up now
# and not on the first request.
Database().close()


# ---------------------------------------------------------------------------
# Privacy: the ONLY way a report leaves the API on public routes.
# Whitelist approach: we copy the safe fields, so student_id (or any new
# sensitive field added later) can never leak by accident.
# ---------------------------------------------------------------------------
PUBLIC_REPORT_FIELDS = [
    "report_id", "major", "title", "type",
    "key_feature_1", "key_feature_2", "key_feature_3", "date",
]


def public_report(report):
    safe = {field: report[field] for field in PUBLIC_REPORT_FIELDS}
    safe["major_name"] = MAJORS.get(report["major"], report["major"])
    return safe


# ---------------------------------------------------------------------------
# Database reads. "ORDER BY rowid" = insertion order, like the old Python lists.
# ---------------------------------------------------------------------------
def find_report(db, report_id):
    return db.fetch_one(
        "SELECT report_id, student_id, major, title, type, "
        "key_feature_1, key_feature_2, key_feature_3, date "
        "FROM reports WHERE report_id = ?", [report_id])


def find_student(db, student_id):
    return db.fetch_one(
        "SELECT student_id, first_name, last_name, double_major, level "
        "FROM students WHERE student_id = ?", [student_id])


def reports_of(db, student_id):
    return db.fetch_all(
        "SELECT report_id, student_id, major, title, type, "
        "key_feature_1, key_feature_2, key_feature_3, date "
        "FROM reports WHERE student_id = ? ORDER BY rowid", [student_id])


def student_with_reports(student, reports):
    """Protected routes only: the student (incl. student_id) + his/her reports nested."""
    result = dict(student)
    result["reports"] = [public_report(r) for r in reports]
    return result


@app.route("/")
def home():
    return jsonify({"message": "TBS PFE API is running!", "docs": "See README.md"})


# ---------------------------------------------------------------------------
# AUTH
# ---------------------------------------------------------------------------
@app.route("/auth/login", methods=["POST"])
def login():
    body = get_json_body()
    require_fields(body, ["username", "password"])
    if not check_credentials(body["username"], body["password"]):
        # Same message for unknown user and wrong password (don't help attackers).
        raise ApiError(401, "Invalid Credentials", "Wrong username or password.")
    return jsonify(create_token_pair(body["username"]))


@app.route("/auth/refresh", methods=["POST"])
def refresh():
    """Send the REFRESH token as 'Authorization: Bearer <refresh_token>'.
    Rotation: the old refresh token is revoked and a brand-new pair is returned."""
    payload = decode_token(get_bearer_token(), "refresh")
    revoke(payload)
    return jsonify(create_token_pair(payload["sub"]))


@app.route("/auth/logout", methods=["POST"])
@token_required
def logout():
    """Revokes the access token in the header, and the refresh token if sent in the
    body as {"refresh_token": "..."}."""
    revoke(g.token)
    revoked = ["access_token"]

    body = request.get_json(silent=True) or {}
    refresh_token = body.get("refresh_token") if isinstance(body, dict) else None
    if refresh_token:
        refresh_payload = decode_token(refresh_token, "refresh")
        if refresh_payload["sub"] != g.current_user:
            raise ApiError(401, "Invalid Token", "This refresh token belongs to another user.")
        revoke(refresh_payload)
        revoked.append("refresh_token")

    return jsonify({"message": f"User '{g.current_user}' logged out.", "revoked": revoked})


# ---------------------------------------------------------------------------
# STUDENTS (all protected: student_id is personal data)
# ---------------------------------------------------------------------------
@app.route("/students", methods=["GET"])
@token_required
def list_students():
    db = get_db()
    students = db.fetch_all(
        "SELECT student_id, first_name, last_name, double_major, level "
        "FROM students ORDER BY rowid")
    # One query for all reports, then grouped by student (instead of 1 query per student).
    all_reports = db.fetch_all(
        "SELECT report_id, student_id, major, title, type, "
        "key_feature_1, key_feature_2, key_feature_3, date "
        "FROM reports ORDER BY rowid")
    by_student = {}
    for r in all_reports:
        by_student.setdefault(r["student_id"], []).append(r)

    result = [student_with_reports(s, by_student.get(s["student_id"], [])) for s in students]
    return jsonify({"count": len(result), "students": result})


@app.route("/students/<student_id>", methods=["GET"])
@token_required
def get_student(student_id):
    db = get_db()
    student = find_student(db, student_id)
    if student is None:
        raise ApiError(404, "Not Found", f"No student found with id '{student_id}'.")
    return jsonify(student_with_reports(student, reports_of(db, student_id)))


@app.route("/students", methods=["POST"])
@token_required
def create_student():
    body = get_json_body()                                  # 400 not JSON
    require_fields(body, STUDENT_REQUIRED_FIELDS)           # 400 missing fields
    reject_unknown_fields(body, STUDENT_REQUIRED_FIELDS)    # 400 extra fields
    s = validate_student(body)                              # 422 bad types/values

    db = get_db()
    with db.transaction():
        if find_student(db, s["student_id"]) is not None:   # 409 duplicate
            raise ApiError(409, "Conflict", "A student with this student_id already exists.")
        db.execute(
            "INSERT INTO students (student_id, first_name, last_name, double_major, level) "
            "VALUES (?, ?, ?, ?, ?)",
            [s["student_id"], s["first_name"], s["last_name"], s["double_major"], s["level"]])

    return jsonify(student_with_reports(find_student(db, s["student_id"]), [])), 201


@app.route("/students/<student_id>", methods=["PUT"])
@token_required
def update_student(student_id):
    """Full update. student_id comes from the URL and cannot change."""
    db = get_db()
    with db.transaction():
        student = find_student(db, student_id)               # 404 unknown student
        if student is None:
            raise ApiError(404, "Not Found", f"No student found with id '{student_id}'.")
        body = get_put_body("student_id", student_id, STUDENT_REQUIRED_FIELDS)  # 400 / 422 id change
        s = validate_student(body)                           # 422 bad types/values
        check_double_major_change(student, s["double_major"],
                                  reports_of(db, student_id))  # 409 relationship rule
        db.execute(
            "UPDATE students SET first_name = ?, last_name = ?, double_major = ?, level = ? "
            "WHERE student_id = ?",
            [s["first_name"], s["last_name"], s["double_major"], s["level"], student_id])

    return jsonify(student_with_reports(find_student(db, student_id), reports_of(db, student_id)))


@app.route("/students/<student_id>", methods=["DELETE"])
@token_required
def delete_student(student_id):
    """A report must always belong to a student, so a student with reports cannot be deleted.
    (The database enforces it too: FOREIGN KEY ... ON DELETE RESTRICT.)"""
    db = get_db()
    with db.transaction():
        student = find_student(db, student_id)
        if student is None:
            raise ApiError(404, "Not Found", f"No student found with id '{student_id}'.")
        count = db.fetch_one("SELECT COUNT(*) AS n FROM reports WHERE student_id = ?",
                             [student_id])["n"]
        if count:
            raise ApiError(409, "Conflict",
                           f"This student still has {count} report(s). Every report must belong to a "
                           f"student, so delete the report(s) first.")
        db.execute("DELETE FROM students WHERE student_id = ?", [student_id])

    return jsonify({"message": f"Student '{student_id}' deleted.", "deleted": student})


# ---------------------------------------------------------------------------
# REPORTS
# ---------------------------------------------------------------------------
@app.route("/reports", methods=["GET"])
def list_reports():
    """Public. Optional filters: ?keyword= &type= &major= &year= (no student_id filter)."""
    keyword = request.args.get("keyword", "").strip().lower()
    rtype = request.args.get("type", "").strip()
    major = request.args.get("major", "").strip()
    year = request.args.get("year", "").strip()

    # Unknown filter values -> 422 (instead of silently returning an empty list).
    errors = []
    if rtype:
        rtype, error = check_choice(rtype, "type", REPORT_TYPES)
        errors.append(error)
    if major:
        major, error = check_choice(major, "major", list(MAJORS))
        errors.append(error)
    if year and not (year.isdigit() and len(year) == 4):
        errors.append("'year' must be a 4-digit year, e.g. 2024.")
    errors = [e for e in errors if e]
    if errors:
        raise ApiError(422, "Unprocessable Entity", "Invalid filter: " + " | ".join(errors))

    # Build the WHERE clause from FIXED pieces of SQL; the values the user typed
    # only ever go into `params` (the ? placeholders), never into the SQL text.
    conditions, params = [], []
    if keyword:
        conditions.append("instr(lower(title || ' ' || key_feature_1 || ' ' || "
                          "key_feature_2 || ' ' || key_feature_3), ?) > 0")
        params.append(keyword)
    if rtype:
        conditions.append("type = ?")
        params.append(rtype)
    if major:
        conditions.append("major = ?")
        params.append(major)
    if year:
        conditions.append("substr(date, 1, 4) = ?")
        params.append(year)

    sql = ("SELECT report_id, student_id, major, title, type, "
           "key_feature_1, key_feature_2, key_feature_3, date FROM reports")
    if conditions:
        sql += " WHERE " + " AND ".join(conditions)
    sql += " ORDER BY date DESC, rowid"                     # newest first

    result = [public_report(r) for r in get_db().fetch_all(sql, params)]
    return jsonify({"count": len(result), "reports": result})


@app.route("/reports/<report_id>", methods=["GET"])
def get_report(report_id):
    """Public. One report, without student data."""
    report = find_report(get_db(), report_id.upper())
    if report is None:
        raise ApiError(404, "Not Found", f"No report found with id '{report_id}'.")
    return jsonify(public_report(report))


@app.route("/reports", methods=["POST"])
@token_required
def create_report():
    """Protected. Full validation + relationship rule. Error messages never echo student_id."""
    body = get_json_body()                                  # 400 not JSON
    require_fields(body, REPORT_REQUIRED_FIELDS)            # 400 missing fields
    reject_unknown_fields(body, REPORT_REQUIRED_FIELDS)     # 400 extra fields
    r = validate_report(body)                               # 422 bad types/values

    db = get_db()
    with db.transaction():
        if find_report(db, r["report_id"]) is not None:     # 409 duplicate
            raise ApiError(409, "Conflict", f"A report with id '{r['report_id']}' already exists.")

        student = find_student(db, r["student_id"])         # 404 unknown student
        if student is None:
            raise ApiError(404, "Not Found", "The referenced student does not exist.")

        check_relationship_rule(student, r["major"],
                                reports_of(db, r["student_id"]))  # 409 relationship rule

        db.execute(
            "INSERT INTO reports (report_id, student_id, major, title, type, "
            "key_feature_1, key_feature_2, key_feature_3, date) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            [r[field] for field in REPORT_REQUIRED_FIELDS])

    return jsonify(public_report(find_report(db, r["report_id"]))), 201


@app.route("/reports/<report_id>", methods=["PUT"])
@token_required
def update_report(report_id):
    """Full update. report_id comes from the URL and cannot change, so the new major/date
    must still match the major code and year inside it."""
    db = get_db()
    with db.transaction():
        report = find_report(db, report_id.upper())         # 404 unknown report
        if report is None:
            raise ApiError(404, "Not Found", f"No report found with id '{report_id}'.")
        body = get_put_body("report_id", report["report_id"], REPORT_REQUIRED_FIELDS)
        r = validate_report(body)                           # 422 bad types/values

        student = find_student(db, r["student_id"])         # 404 unknown student
        if student is None:
            raise ApiError(404, "Not Found", "The referenced student does not exist.")

        # The report being edited does not count against the rule (it is replaced, not added).
        check_relationship_rule(student, r["major"], reports_of(db, r["student_id"]),
                                ignore_report_id=report["report_id"])  # 409 relationship rule

        db.execute(
            "UPDATE reports SET student_id = ?, major = ?, title = ?, type = ?, "
            "key_feature_1 = ?, key_feature_2 = ?, key_feature_3 = ?, date = ? "
            "WHERE report_id = ?",
            [r["student_id"], r["major"], r["title"], r["type"], r["key_feature_1"],
             r["key_feature_2"], r["key_feature_3"], r["date"], report["report_id"]])

    return jsonify(public_report(find_report(db, report["report_id"])))


@app.route("/reports/<report_id>", methods=["DELETE"])
@token_required
def delete_report(report_id):
    db = get_db()
    with db.transaction():
        report = find_report(db, report_id.upper())
        if report is None:
            raise ApiError(404, "Not Found", f"No report found with id '{report_id}'.")
        db.execute("DELETE FROM reports WHERE report_id = ?", [report["report_id"]])

    return jsonify({"message": f"Report '{report['report_id']}' deleted.",
                    "deleted": public_report(report)})


# ---------------------------------------------------------------------------
# DEMO ONLY: proves the 500 handler returns clean JSON without a stack trace.
# Switch off with ENABLE_ERROR_DEMO_ROUTE = False in config.py.
# ---------------------------------------------------------------------------
if ENABLE_ERROR_DEMO_ROUTE:
    @app.route("/debug/error", methods=["GET"])
    def demo_server_error():
        return 1 / 0  # deliberate crash


if __name__ == "__main__":
    app.run(debug=DEBUG)
