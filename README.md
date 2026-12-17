# TBS PFE API

A small Flask REST API that gives Tunis Business School students access to previous
PFE (Projet de Fin d'Études) reports and lets them explore topics.

- **SQLite database** (`data/tbs_pfe.db`, built-in `sqlite3`, no ORM): data survives restarts.
- **JWT auth** with access + refresh tokens, refresh **rotation** and **logout** (in-memory blocklist).
- **Privacy**: a student's ID (CIN-inspired) is never returned by a public route.
- **Every response is JSON**, including all errors.

### At a glance

| | |
|---|---|
| **Stack** | Python · Flask · SQLite · JWT · Docker (gunicorn) · Postman / Insomnia |
| **Features** | Public search of reports (keyword, type, major, year) · protected create / update / delete · token login, refresh and logout |
| **Data quality** | Body checks (400), value checks (422), relationship rules and constraints (409), JSON error handlers |
| **Run it** | Create `.env` from `.env.example`, run `docker compose up --build`, then open `http://127.0.0.1:5000` ([full setup](#setup-and-run-windows-powershell)) |
| **Try it** | Ready-made Postman and Insomnia collections in `postman/` and `insomnia/` |

## Project structure

| File | Role |
|---|---|
| `app.py` | Flask app and all routes; `public_report()` privacy serializer |
| `auth.py` | Users (hashed passwords), JWT create/check, blocklist, `@token_required` |
| `validators.py` | Body checks (400), value checks (422), relationship rule (409) |
| `errors.py` | `ApiError` + JSON error handlers (404, 405, 500, ...) |
| `config.py` | Settings: database path, token lifetimes, majors, report types, levels |
| `db.py` | SQLite: `Database` class (connection, schema, seed), one connection per request, `--reset` |
| `data.py` | Seed data only: 8 students, 9 reports, 2 users (inserted when the database is created) |
| `data/` | Holds `tbs_pfe.db`, created automatically (not committed) |
| `postman/` | Postman collection + environment |
| `insomnia/` | Insomnia collection (with environment) |
| `Dockerfile` | Recipe for the Docker image (Python + gunicorn, port 5000) |
| `docker-compose.yml` | Runs the container: port mapping + environment variables |
| `.dockerignore` | Files kept out of the image (`.venv`, `.git`, `logs`, collections...) |
| `.env.example` | Template for `.env` (JWT secret, token lifetime); `.env` itself is not committed |
| `logs/DOCKER_LOG.md` | Step-by-step log of the Docker setup |
| `logs/DB_LOG.md` | Step-by-step log of the move to SQLite |

## Setup and run (Windows PowerShell)

```powershell
python -m venv .venv                 # only the first time
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python app.py
```

The API runs on `http://127.0.0.1:5000`.

### Short token for the demo (30 seconds)

Either edit `ACCESS_TOKEN_EXPIRES_SECONDS` in `config.py`, or without touching code:

```powershell
$env:ACCESS_TOKEN_EXPIRES_SECONDS=30; python app.py
```

Access tokens default to 5 minutes, refresh tokens to 1 day. Close the terminal (or run
`Remove-Item Env:ACCESS_TOKEN_EXPIRES_SECONDS`) to go back to 5 minutes.

### Demo users

| Username | Password |
|---|---|
| `admin` | `Admin@TBS2026` |
| `tbs_student` | `Pfe@2026` |

They are stored in the `users` table, as scrypt hashes only (`werkzeug.security`), never in plain text.

## Run with Docker

Needs Docker Desktop running. No venv and no `pip install` are needed: everything is
installed inside the container. `python app.py` still works the same way for local runs.

**First time only**, create your `.env` file (it holds the JWT secret and is not committed):

```powershell
Copy-Item .env.example .env
python -c "import secrets; print(secrets.token_hex(32))"   # paste the result as SECRET_KEY in .env
```

**Start and stop:**

```powershell
docker compose up --build        # build the image and start the API (Ctrl+C to stop)
docker compose up --build -d     # same, but in the background
docker compose down              # stop and remove the container
```

The API is on `http://127.0.0.1:5000`, so the Postman and Insomnia collections work unchanged.
The server is gunicorn with debug off. It runs **one worker on purpose**: the data is in SQLite
(shared), but the logout blocklist is still in memory and must be shared by every request.

The database file is in the `data\` folder on your Windows disk (mounted into the container
as `/app/data`), so it **survives `docker compose down`** and you can open it from Windows.

> **Stop `python app.py` before using Docker.** If a local server is still running, it also
> listens on `127.0.0.1:5000`, and Postman (which uses `127.0.0.1`) talks to it instead of the
> container. Both would then use the same `.db` file.

**Change the token lifetime** (for example 30 seconds for the expiry demo). Either set
`ACCESS_TOKEN_EXPIRES_SECONDS=30` in `.env`, or just for one run:

```powershell
$env:ACCESS_TOKEN_EXPIRES_SECONDS=30; docker compose up -d
```

`up` recreates the container with the new value, with no rebuild needed. Check it in the
`access_expires_in` field of the login response. Run `Remove-Item Env:ACCESS_TOKEN_EXPIRES_SECONDS`
and `docker compose up -d` again to go back to the `.env` value.

**See the logs** (every request plus any error):

```powershell
docker compose logs -f           # Ctrl+C stops following; the API keeps running
```

**Reset the data** (back to the 8 students / 9 reports): run it **inside** the container:

```powershell
docker compose exec api python db.py --reset
```

`docker compose restart` no longer resets anything: the data is kept on purpose.

If you change the code, run `docker compose up --build` again so the image picks it up.

## Endpoints

| Method | URL | Auth | Description |
|---|---|---|---|
| POST | `/auth/login` | – | Body `{"username","password"}` → `access_token` + `refresh_token` |
| POST | `/auth/refresh` | Bearer **refresh** token | New access + refresh token; old refresh token revoked |
| POST | `/auth/logout` | Bearer access token | Revokes the access token (+ `{"refresh_token": "..."}` if sent in body) |
| GET | `/reports` | Public | List reports. Filters: `keyword`, `type`, `major`, `year` |
| GET | `/reports/<report_id>` | Public | One report |
| POST | `/reports` | Bearer access token | Create a report (full validation + relationship rule) |
| PUT | `/reports/<report_id>` | Bearer access token | Full update (all fields except `report_id`; same validation + rule) |
| DELETE | `/reports/<report_id>` | Bearer access token | Delete a report |
| GET | `/students` | Bearer access token | All students with their reports nested |
| GET | `/students/<student_id>` | Bearer access token | One student with their reports |
| POST | `/students` | Bearer access token | Create a student |
| PUT | `/students/<student_id>` | Bearer access token | Full update (all fields except `student_id`) |
| DELETE | `/students/<student_id>` | Bearer access token | Delete a student (only if they have no reports) |

Header format: `Authorization: Bearer <token>`. Each JWT has a `type` claim (`access` /
`refresh`), so one cannot be used in place of the other.

Example: `GET /reports?keyword=power bi&major=BA&year=2023`

## Data model

**Student**: `student_id` (string, exactly 8 digits, unique), `first_name`, `last_name`,
`double_major` (0 or 1), `level` (`freshman` / `sophomore` / `junior` / `senior`).
Level never blocks a report.

**Report**: `report_id` (`TBS-PFE-YYYY-MAJOR-NNN`, e.g. `TBS-PFE-2024-BA-017`, unique),
`student_id` (internal, never public), `major` (`BA`, `FIN`, `MKT`, `ACC`, `IT`, `IBE`),
`title`, `type` (`Internship report` / `Research thesis` / `Entrepreneurial project`),
`key_feature_1..3`, `date` (`YYYY-MM-DD`, real date, not in the future).
The major code and year inside `report_id` must match `major` and `date`.

### Relationship rule

A report belongs to exactly 1 student. A student has 1..2 reports:

- `double_major = 0` → at most **1** report
- `double_major = 1` → at most **2** reports, in **different** majors

Violations return **409 Conflict**. The rule is also enforced on updates and deletes:

- `PUT /reports/<id>` re-checks the rule (the report being edited doesn't count against itself),
  e.g. moving a report to a single-major student who already has one → 409.
- `PUT /students/<id>` refuses `double_major: 0` while the student holds 2 reports → 409.
- `DELETE /students/<id>` refuses a student who still has reports (a report must always
  belong to a student) → 409.
- IDs come from the URL and cannot be changed by PUT → 422.

### Privacy rule

Every report that leaves the API goes through `public_report()`, which **copies only
whitelisted fields**, so `student_id` can never leak, even if new fields are added later.
Error messages on report routes never echo a student ID. Student IDs are visible only on
the token-protected `/students` routes. Request **D01** in the collections proves it.

## Database

SQLite, through Python's built-in `sqlite3` module. There is no ORM, so every SQL statement is
visible in `db.py` and `app.py`.

- **File:** `data/tbs_pfe.db`. It is created automatically on the first run, together with the
  tables and the seed data from `data.py`. Change the location with the `DB_PATH` environment
  variable (Docker sets `DB_PATH=/app/data/tbs_pfe.db`).
- **Persistence:** data is kept across restarts. Only `--reset` brings back the seed data.
- **Not committed:** `data/*.db` is in `.gitignore`.

### Schema

```sql
CREATE TABLE students (
    student_id   TEXT    PRIMARY KEY,
    first_name   TEXT    NOT NULL,
    last_name    TEXT    NOT NULL,
    double_major INTEGER NOT NULL CHECK (double_major IN (0, 1)),
    level        TEXT    NOT NULL CHECK (level IN ('freshman', 'sophomore', 'junior', 'senior'))
);

CREATE TABLE reports (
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
CREATE INDEX idx_reports_student_id ON reports(student_id);

CREATE TABLE users (
    username      TEXT PRIMARY KEY,
    password_hash TEXT NOT NULL
);
```

### Relationship

```
students 1 ──────< reports        one student has 1..2 reports, a report has exactly 1 student
   student_id  ◄──  student_id    (foreign key)
```

- **`REFERENCES students(student_id)`**: a report cannot point to a student who doesn't exist.
- **`ON DELETE RESTRICT`**: a student who still has reports cannot be deleted.
- **`PRAGMA foreign_keys = ON`** is run on **every** connection. SQLite has foreign keys **off** by
  default, and the setting only lasts for one connection.
- The "max 1 or 2 reports, in different majors" rule needs to count and compare rows, so it stays in
  Python (`validators.py`). It runs inside a transaction (`BEGIN IMMEDIATE`), so two requests sent at
  the same moment cannot both pass the check.

**Two layers of protection.** The routes check everything first, to give precise messages
(400 / 404 / 409 / 422, exactly as before). The database constraints (`PRIMARY KEY`,
`FOREIGN KEY`, `CHECK`) are the safety net. If one of them ever fails, the client gets a JSON
**409**, never a 500.

### How the code talks to the database

- **`Database` class** (`db.py`): creating it opens the connection, creates the file and tables if
  missing, and seeds them the first time.
- **One connection per request**: `get_db()` stores it in Flask's `g`, and it is closed when the request
  ends (`teardown_appcontext`). A SQLite connection must not be shared between gunicorn threads.
- **Parameterized queries only**: values always go through `?` placeholders, never string formatting:

  ```python
  db.fetch_one("SELECT password_hash FROM users WHERE username = ?", [username])
  ```

  `sqlite3` sends the value separately from the SQL, so input like `' OR '1'='1` is only text and
  can't change the query (no SQL injection).

### Reset to the seed data

```powershell
python db.py --reset                           # local
docker compose exec api python db.py --reset   # Docker (runs inside the container)
python db.py                                   # just show the tables and row counts
```

It drops the 3 tables, recreates them and inserts the 8 students, 9 reports and 2 users again.

### Open it in DB Browser for SQLite

1. Install **DB Browser for SQLite** (free, <https://sqlitebrowser.org>).
2. Click the small arrow next to **Open Database** → **Open Database Read Only...**, then choose
   `data\tbs_pfe.db` in the project folder.
3. Tabs:
   - **Database Structure**: the 3 tables, their columns and the index.
   - **Browse Data**: the rows. Pick a table in the dropdown.
   - **Execute SQL**: run your own queries (▶ or Ctrl+Enter), for example:

     ```sql
     SELECT s.first_name, s.last_name, r.major, r.title
     FROM reports r JOIN students s ON s.student_id = r.student_id
     ORDER BY s.last_name;
     ```

4. Click **Close Database** when you are done.

> **Write from one side only.** SQLite's file lock does **not** cross from Windows into the Docker
> container (tested: see `logs/DB_LOG.md`). While the container is running, only open the file
> **read-only** from Windows, and reset with `docker compose exec`. To edit data by hand in DB Browser,
> first stop the API (`docker compose stop`, or Ctrl+C on `python app.py`), then click **Write
> Changes**, close the database and start the API again.

## Errors

Every error has the same shape:

```json
{"error": "Unprocessable Entity", "message": "'double_major' must be 0 (single major) or 1 (double major), got 3.", "status": 422}
```

| Code | When |
|---|---|
| 400 | Body missing / not JSON / not an object, missing fields, unknown fields |
| 401 | Missing token, malformed header, invalid token, **expired token** ("use /auth/refresh"), revoked token, wrong token type, bad credentials |
| 404 | Unknown report, unknown student, unknown route |
| 405 | Wrong HTTP method (e.g. `DELETE /reports`, `PATCH /students/<id>`) |
| 409 | Duplicate `student_id` / `report_id`, relationship rule (on POST, PUT and DELETE), any database constraint (safety net) |
| 422 | Wrong types or values (e.g. `double_major: 3`, `level: "master"`, bad date, bad ID format, unknown major/type, invalid filters); all problems listed at once |
| 503 | Database locked by another program for more than 10 seconds (try again) |
| 500 | Unexpected crash → generic JSON, never a stack trace (demo: `GET /debug/error`, disable with `ENABLE_ERROR_DEMO_ROUTE = False`) |

## Testing with Postman and Insomnia

Both collections use the variables `base_url`, `access_token`, `refresh_token`
(+ `old_refresh_token` for the rotation demo). Tokens are **saved automatically** after
login and refresh.

**Folders** (80 requests):

1. **Demo script** (D01–D14): auth flow (token, expiry, refresh rotation, logout). Video part 1.
2. **CRUD tour** (C00–C18): POST, GET All, GET By Id, PUT, DELETE for both lists. Video part 2.
3. **Error cases** (E00–E44): every 400 / 401 / 404 / 405 / 409 / 422 / 500.

**Reset the database before a run** (`python db.py --reset`, or `docker compose exec api python db.py --reset`
in Docker): data is saved, and some requests create or delete data. With the 30-second token
the whole collection passes in one run (80 requests, 280 assertions). To run folders one by one
(e.g. folder 2 with the normal 5-minute token), reset before each folder.

### Postman

1. **Import** → select both files in `postman/`.
2. Top-right environment dropdown → **TBS PFE Local**.
3. Each request has tests (status code, error format, privacy, token saving).
   Run one by one, or right-click the collection → **Run collection**.
4. D07 waits `wait_seconds` (default 35) before sending, to let a 30-second token expire.
   Set it to `0` if you prefer to wait yourself.

Command line (optional): `npx newman run postman/TBS_PFE_API.postman_collection.json -e postman/TBS_PFE_Local.postman_environment.json`

### Insomnia

1. **Import** → `insomnia/TBS_PFE_API.insomnia.json`.
2. Environment dropdown → **TBS PFE Local**.
3. After-response scripts save the tokens and run the checks (Insomnia 9+). On older
   versions, copy `access_token` / `refresh_token` from the login response into the
   environment by hand.
4. Before D07, wait ~30 seconds yourself.

## Demo script (video)

The full screen-by-screen script with narration is in [VIDEO_SCRIPT.md](VIDEO_SCRIPT.md).

**Part 1: auth flow** (`$env:ACCESS_TOKEN_EXPIRES_SECONDS=30; python app.py`, folder 1)

| # | Request | Expected |
|---|---|---|
| D01 | GET `/reports` | 200, no `student_id` anywhere |
| D02 | GET `/reports?keyword=machine learning&major=BA` | 200, 1 result |
| D03 | GET `/reports/TBS-PFE-2024-BA-017` | 200 |
| D04 | GET `/students` (no token) | 401 |
| D05 | POST `/auth/login` | 200, tokens saved |
| D06 | GET `/students` | 200 |
| D07 | wait 30 s → GET `/students` | 401 "Access token expired, use /auth/refresh." |
| D08 | POST `/auth/refresh` | 200, new pair, old refresh revoked |
| D09 | GET `/students` | 200 |
| D10 | POST `/reports` for Yasmine (single major, has 1) | 409 relationship rule |
| D11 | POST `/reports` with bad data | 422, all problems listed |
| D12 | POST `/auth/refresh` with the OLD refresh token | 401 revoked |
| D13 | POST `/auth/logout` | 200 |
| D14 | GET `/students` with the same token | 401 revoked |

**Part 2: CRUD tour** (`python db.py --reset`, then restart with `python app.py`, folder 2)

| # | Request | Expected |
|---|---|---|
| C00 | POST `/auth/login` | 200 |
| C01–C02 | GET `/students`, GET `/students/09876543` | 200 (Aziz: 2 reports nested) |
| C03 | POST `/students` (Rania) | 201 |
| C04 | PUT `/students/10203040` | 200 (level → senior, double_major → 1) |
| C05–C06 | DELETE `/students/10203040`, then GET it | 200, then 404 |
| C07–C08 | GET `/reports`, GET `/reports/TBS-PFE-2024-BA-017` | 200 (public) |
| C09 | POST `/reports` (Ranim, 1st report) | 201 |
| C10 | PUT `/reports/TBS-PFE-2025-IT-030` | 200 (title + features updated) |
| C11–C12 | POST `/reports` for Nour in MKT, GET Nour | 201, then 2 reports |
| C13–C14 | DELETE `/reports/TBS-PFE-2025-IT-030`, then GET it | 200, then 404 |
| C15–C18 | filters, `/`, logout | 200 |

**Part 3 (highlights from folder 3)**: E42 / E43 / E44 (relationship rule on PUT and DELETE),
E34 (500 with no stack trace).
