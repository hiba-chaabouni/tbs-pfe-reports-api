# Image for the TBS PFE API. Build and run with: docker compose up --build
FROM python:3.14-slim

# Print logs straight away (no buffering) and don't write .pyc files.
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PIP_NO_CACHE_DIR=1 \
    FLASK_DEBUG=0 \
    DB_PATH=/app/data/tbs_pfe.db

WORKDIR /app

# Dependencies first, so Docker reuses this layer when only the code changes.
# gunicorn is only needed inside the container (it does not run on Windows).
COPY requirements.txt .
RUN pip install -r requirements.txt gunicorn==23.0.0

COPY . .

# Run as a normal user, not root. UID 1000 = the usual first user on a Linux host,
# so files it writes in the mounted ./data folder belong to that user too.
# data/ is where the SQLite file lives (mounted from ./data by docker-compose.yml);
# appuser must own it to create the .db file and its temporary -journal file.
RUN useradd --create-home --uid 1000 appuser \
    && mkdir -p /app/data && chown appuser:appuser /app/data
USER appuser

EXPOSE 5000

# 0.0.0.0 = reachable from outside the container (Postman on Windows).
# ONE worker on purpose: the data is in SQLite (shared), but the revoked-token
# blocklist is still in memory, so several workers would each have their own copy and
# a logged-out token would still work in another worker. Threads handle parallel
# requests; each request opens its own database connection.
# "--access-logfile -" prints every request to the logs (docker compose logs -f).
CMD ["gunicorn", "--bind", "0.0.0.0:5000", "--workers", "1", "--threads", "4", \
     "--access-logfile", "-", "app:app"]
