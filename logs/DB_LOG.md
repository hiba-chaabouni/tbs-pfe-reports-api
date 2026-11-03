# Database log: TBS PFE API

A dated, step-by-step record of replacing the in-memory Python lists with a SQLite database.
New entries go at the bottom.

**Requirements from the professor:** `db.py` with a `Database` class; SQLite through the built-in
`sqlite3` module (no ORM, so the SQL is visible); file `data/tbs_pfe.db`, path configurable with
`DB_PATH`; tables `students`, `reports` (foreign key, `ON DELETE RESTRICT`) and `users`;
`PRAGMA foreign_keys = ON`; seed data; `python db.py --reset`; parameterized queries only;
everything else (status codes, messages, privacy, collections) unchanged.

---

## 2026-10-31: Phase 1, `db.py` (connection, schema, seed, reset)

### Files
| File | Change |
|---|---|
| `db.py` | **New.** `Database` class, schema, seed, reset, `get_db()` / `close_db()` for Flask |
| `config.py` | `DB_PATH` from the environment, default `data/tbs_pfe.db` next to the code |
| `data.py` | Now seed data only. The 2 users (already hashed) moved here from `auth.py` |
| `.gitignore` | `data/*.db` and `data/*.db-journal` (the temporary file SQLite writes during a change) |

### What `Database()` does when it is created
1. Creates the `data/` folder if needed. `sqlite3.connect()` creates the `.db` file if it is missing.
2. `PRAGMA foreign_keys = ON`. SQLite has foreign keys **off** by default, and the setting is per
   connection, so it must be run on every new connection.
3. If one of the 3 tables is missing: `CREATE TABLE IF NOT EXISTS ...`. When the tables are brand new,
   it also inserts the 8 students, 9 reports and 2 users from `data.py`.

Extra: an index on `reports(student_id)`, because "all reports of this student" is the query the
relationship rule runs all the time.

### Checks run
```powershell
python db.py            # first run  -> file created: students 8, reports 9, users 2, foreign_keys = 1
python db.py            # second run -> same counts (no second seed)
python db.py --reset    # dropped, recreated, seeded again -> 8 / 9 / 2
```
A test script also tried to break each rule directly in SQL:

| Attempt | Result |
|---|---|
| Report for a student that doesn't exist | `FOREIGN KEY constraint failed` |
| Delete a student who has reports | `FOREIGN KEY constraint failed` (RESTRICT) |
| Duplicate `student_id` | `UNIQUE constraint failed: students.student_id` |
| `double_major = 2` / `level = 'master'` | `CHECK constraint failed` |
| Seeded hashes vs `Admin@TBS2026` / `Pfe@2026` | both match |
| `student_id = ?` with `x' OR '1'='1` | 0 rows (the value is only text, the query is not changed) |
| Insert a row, close, reopen | still there |

### Problems met
- **Two processes starting at the same time could both seed the database.** Fixed: the
  create-and-seed step runs inside `BEGIN IMMEDIATE` (a write lock), so only one of them does it.
- **That lock would have been taken on every request.** Every request creates a `Database`, so it
  would briefly lock the whole file. Fixed: first a cheap check ("are the 3 tables there?"). The lock
  is taken only when something is missing.
- **One SQL statement in the summary used an f-string** (table names can't be `?` placeholders).
  Rewritten as one fixed query, so the code has no exception to the "no string formatting in SQL" rule.

---

## 2026-10-31: Phase 2, every route on the database

### Files
| File | Change |
|---|---|
| `app.py` | The lists are gone. Every route reads and writes the tables through `get_db()` |
| `auth.py` | Login runs `SELECT password_hash FROM users WHERE username = ?`. The revoked-token blocklist stays in memory, as allowed |
| `db.py` | New `transaction()` helper |
| `errors.py` | A failed database constraint becomes a JSON **409**, not a 500 |

### How the routes work now
- **One connection per request**: opened by `get_db()` and stored in Flask's `g`, closed by
  `teardown_appcontext` when the request ends. gunicorn runs 4 threads, and a sqlite3 connection must not be
  shared between threads.
- **Write routes** use `with db.transaction(): checks... then INSERT/UPDATE/DELETE`. The checks run in
  the same order as before (404 → 400 → 422 → 409), so every status code and message is unchanged. If a
  check fails, the transaction is rolled back and nothing is saved.
- **Order of lists**: `ORDER BY rowid` (insertion order, like the old list) and `ORDER BY date DESC, rowid`
  for `/reports` (newest first; equal dates keep their order, like Python's stable sort).
- **Filters** in `GET /reports` are `WHERE` conditions. The SQL text is built only from fixed
  pieces; whatever the user typed goes into `?` placeholders.

### Checks run
| Check | Result |
|---|---|
| Newman, full collection, **before** the change (baseline, in-memory) | 80 requests, 280 assertions, 0 failed |
| Newman, full collection, **after** the change, after `python db.py --reset` | **80 requests, 280 assertions, 0 failed** |
| JSON of 17 read routes, old version vs new | identical, byte for byte |
| Restart the server without reset | data kept (9 students / 11 reports after the Newman run) |
| 20 `POST /reports` **at the same time** for Ranim (single major, 0 reports) | 1 × 201, 19 × 409, 1 report in the database |
| Constraint failure forced by bypassing the route checks | JSON 409 |

Command used (30-second token, so D07 "expired" works in the same run):
```powershell
python db.py --reset
$env:ACCESS_TOKEN_EXPIRES_SECONDS=30; python app.py
npx newman run postman/TBS_PFE_API.postman_collection.json -e postman/TBS_PFE_Local.postman_environment.json
```

### Problems met
- **The relationship rule is "check, then insert".** Two requests sent at the same moment could both pass
  the check and give a single-major student 2 reports. Fixed with `BEGIN IMMEDIATE` around the check and the
  insert, so the second request waits for the first one. Proved by the 20-parallel-request test.
- **`execute()` committed straight away.** Inside a transaction, it would have saved the first statement
  even if a later check failed. Fixed: inside `transaction()`, it no longer commits by itself.
- **The collection changes the data**, and now the data is kept. Run `python db.py --reset` before a full
  run or a demo, or results depend on the previous run.
- **Known limit:** keyword search uses SQLite's `lower()`, which only lowercases A–Z. Accented capitals
  (e.g. `É`) would not match their lowercase form. All titles are in English, so no request is affected.

---

## 2026-10-31: Phase 3, Docker volume and documentation

### Files
| File | Change |
|---|---|
| `docker-compose.yml` | `volumes: - ./data:/app/data`. The `.db` file lives on the Windows disk |
| `Dockerfile` | `DB_PATH=/app/data/tbs_pfe.db`; `appuser` gets UID 1000 and owns `/app/data`; comment on why there is still 1 worker |
| `.dockerignore` | `data/`, so a local `.db` file is never copied into the image |
| `errors.py` | "database is locked" becomes a JSON **503** (try again) instead of a 500 |
| `README.md` | New "Database" section; updated the parts that still said "in memory" / "reset with restart" |

### Checks run
```powershell
docker compose up --build -d                     # with data\ empty
docker compose exec api ls -ln /app/data         # tbs_pfe.db created at startup, owner 1000 (appuser, not root)
# -> the file also appears in the Windows data\ folder
docker compose exec api python db.py --reset     # reset INSIDE the container -> 8 / 9 / 2
npx newman run ... --env-var "base_url=http://[::1]:5000"
#   -> 80 requests, 280 assertions, 0 failed; all 80 requests present in the CONTAINER access log
docker compose down; docker compose up -d        # data still there: 9 students / 11 reports
docker compose exec api python db.py --reset     # back to the seed
```
E34 (`/debug/error`): the client gets clean JSON. The full Python error appears only in `docker compose logs`.

### Problems met
- **The first Docker test results came from the wrong server.** A local `python app.py` (started
  earlier for Phase 2 testing) was still listening on `127.0.0.1:5000`. Docker listens on all
  addresses, but on Windows a program listening on the exact address `127.0.0.1` gets the request first.
  So Newman (`base_url = 127.0.0.1`) was talking to the local server, not the container. Both servers use
  the same `data\tbs_pfe.db`, so everything looked fine. **Found** because the container log showed
  no requests. **Fixed for testing** by calling `[::1]` (IPv6 localhost, which only Docker listens on) and
  counting the requests in the container log. **Rule for the demo: stop `python app.py` before
  `docker compose up`.** (Added to the README.)
- **SQLite's lock does not cross from Windows into the container.** Test: a program on Windows held a
  write lock on the file, and the container still wrote at the same moment (201 straight away). Docker
  Desktop shares the folder, but not the file locks. Two writers who can't see each other's lock can
  corrupt the database. **Rule: while the container runs, only write from inside it**
  (`docker compose exec api python db.py --reset`); open the file read-only in DB Browser; to edit by hand,
  stop the API first. (Added to the README.)
- **"database is locked" was a 500.** Inside the container, locks do work. A second writer waits up to
  10 seconds (`timeout=10`), then sqlite3 raises `OperationalError: database is locked`. The generic
  handler turned that into a 500. Fixed: it is now a 503 with "The database is busy... try again".
  Tested by holding a lock inside the container: 503 after 10.2 s, then 201 once the lock was released.
- **`docker compose exec api ls /app/data` failed in Git Bash** (`cannot access 'C:/Program Files/Git/app/data'`).
  Git Bash rewrites paths that start with `/`. Not a problem in PowerShell. In Git Bash, set
  `MSYS_NO_PATHCONV=1` first.
- **Permissions:** the container runs as `appuser`, not root. `/app/data` is created and owned by
  `appuser` in the image, so the user can create the `.db` file and the `-journal` file next to it. With the
  Windows folder mounted on top, Docker Desktop lets the container write there. The file shows owner 1000
  inside the container and the Windows user outside.
