# Analytical Dashboard Platform

This repository contains the React frontend and FastAPI backend for the Analytical Dashboard Platform.

## Account flow

- Registration emails the username and temporary password to the supplied email address.
- Users sign in with their username or email and password, then verify a one-time email code to receive a bearer access token.
- Temporary-password sign-ins must change the password before accessing the platform.
- Forgot password sends a one-time code to the registered email; the code expires after 10 minutes and allows at most five attempts.
- Protected API routes require that token.
- Users can change their password through `POST /api/auth/change-password`; this verifies the current password and clears the temporary-password requirement.
- Password recovery uses `POST /api/auth/password/forgot` followed by `POST /api/auth/password/reset`.
- Successful sign-in returns a short-lived access token and sets a rotating refresh token in an HttpOnly cookie. The browser keeps the access token in memory; `POST /api/auth/refresh` rotates the refresh session and `POST /api/auth/logout` revokes it.
- New accounts use the `analyst` role. The supported roles are `analyst` and `admin`; protected API routers check the persisted role. Assign an administrator through an authorized database operation rather than public registration.
- Authentication endpoints use Redis-backed request limits. Structured JSON request logs include a request ID, method, path, status, and duration; request bodies and credentials are not logged.

## Email setup

1. Copy `backend/.env.example` to `backend/.env`.
2. Set `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, and `SMTP_PASSWORD` to the values from your email provider. Leave the username and password empty if your SMTP server does not require authentication.
3. Use `SMTP_USE_TLS=true` for a STARTTLS connection (typically port 587), or set `SMTP_USE_TLS=false` and `SMTP_USE_SSL=true` for implicit TLS (typically port 465). Do not enable both.
4. Set `EMAIL_FROM` to a sender address permitted by your SMTP provider. For Gmail, this must be the same Gmail address as `SMTP_USERNAME` (Gmail rejects `noreply@example.com`). Use a Google App Password, not your normal Gmail password.
5. Set `JWT_SECRET_KEY` to a long, random value. Never commit `backend/.env` or share its secrets.
6. Restart the backend after changing environment values.

The sign-in code expires after 10 minutes, permits at most five verification attempts, and can be resent after a 60-second cooldown.
Registration, sign-in verification, and password recovery all require working SMTP settings. If they are missing or invalid, the backend returns an explicit email-delivery error and does not complete registration.

## Project layout

- `frontend/` — React application.
- `backend/` — FastAPI application with API, models, schemas, and service modules.

The registration and login screens use the backend authentication API.

## Dataset dashboard

- The dashboard lists datasets owned by the signed-in user. Dataset uploads require the user's access token.
- Database tables are managed by Alembic migrations; the API no longer changes schema during startup. Existing database owners should verify the current schema matches the baseline before stamping it.
- The upload flow supports 20 data formats: CSV, TSV, delimited TXT, XLSX, XLS, ODS, JSON, JSONL, XML, Parquet, Feather, ORC, Avro, SAS7BDAT, SAS XPORT, SPSS SAV, Stata DTA, DBF, GeoJSON, and SQLite. `.db`, `.sqlite3`, and `.ndjson` are also accepted aliases.
- Users can select multiple files or a folder; each supported file is saved as its own dataset. Uploading stores the files without analyzing them. For a multi-file selection, **Generate dashboard for all files** analyzes each file in sequence and presents one folder dashboard with separate per-file visualizations and quality review; unrelated tables are not merged. The preparation flow infers column types, profiles values, and flags missing values, duplicates, and numeric outliers without modifying source files. Report creation remains a separate action.
- Each dataset upload supports files up to 2 GiB (2 GB). Files are copied to storage in bounded chunks, and dashboard page loads avoid reading large files into memory for previews. Analysis uses a background job and has a 1,000,000-row and 500-column limit; the upload-size limit does not guarantee that every 2 GiB file can be analyzed within available server memory.
- The application server and any reverse proxy/load balancer must be configured to accept request bodies up to at least 2 GiB and allow long upload timeouts. With local storage, uploaded files are stored under `backend/.data/datasets/`; use persistent storage with sufficient capacity.
- Dataset metadata and version statistics are stored in PostgreSQL. `STORAGE_BACKEND=local` stores files under `backend/.data/`, which is excluded from Git; keep that directory on persistent storage and include it in backups. Set `STORAGE_BACKEND=s3` with the MinIO/S3 settings in `backend/.env` to write new files to the configured object store. Existing local file references remain readable after switching new writes to S3.
- Install the backend dependencies with `python -m pip install -r backend/requirements.txt`. The upload and format-preview endpoints use `python-multipart` and format-specific parser packages.
- The generated dashboard presents dataset metrics and plain-language insights with data-driven category bar, column, pie, or donut charts; numeric histograms and summary profiles; missing-value charts; and (when multiple numeric fields are available) a correlation heatmap. Users can switch category chart styles, choose columns, select visible sections, rename the dashboard, and save their layout. The dashboard can be printed or saved as PDF through the browser's print dialog.
- Analysis and dashboard creation are separate from report creation. From Reports, users generate a PDF or Excel (`.xlsx`) report, preview it before downloading, and choose whether to save a copy locally. PDF reports preview in the browser; Excel reports show a structured content preview. Report metadata is stored in PostgreSQL and files use the configured storage backend.
- The Dashboard links to a searchable Data catalogue (`/datasets`), per-dataset preview and analysis details (`/datasets/{id}`), and a standalone Quality checks page (`/quality`). These pages use the existing authenticated dataset, analysis, and quality APIs.
- Dataset, report, and dashboard-download APIs are authenticated and scoped to the signed-in user. Downloading a report saves a copy to the user's device while the server copy remains available on Reports. Downloading a dashboard summary CSV also stores a server copy in the configured storage backend; saved dashboard summaries can be re-downloaded or removed from the Dashboard Downloads menu. Deleting a dataset removes its stored versions, generated reports, and saved dashboard summaries.
- Analysis and quality checks run in a background worker. CSV input is processed in chunks and Parquet, Feather, and ORC use PyArrow batches; other supported formats still use compatibility parsers that may load the file into memory. Large files can still exceed worker memory, so the 2 GiB upload limit is not a promise that every file can be analyzed on a given machine.
- Audit events are recorded for sign-in outcomes, dataset uploads/deletions, report downloads/deletions, dashboard export downloads/deletions, and account deletion. Audit details omit sensitive values; the caller commits the event with its related database operation where possible.
- Account settings are organized into Account, Security, Privacy & data, Display & accessibility, and Home preferences sections. Users can update their name, phone, organization, and job title through authenticated `PATCH /api/settings/profile`. Sign-in email changes require the current password and verification of a code sent to the new address; the previous address receives a security notice. Password changes use the existing authenticated password endpoint, and the Security section lets users sign out of the current browser.
- Main preferences (light/dark theme, text size, high contrast, reduced motion, post-sign-in landing page, and Home featured public-data example) and separate dashboard defaults (dataset, view, time range, and report format) are saved per user in PostgreSQL through the authenticated `/api/settings` endpoint. Existing accounts receive defaults automatically.
- Original uploaded dataset files are not currently exposed as downloads. Report and dashboard files are stored on the server and copied to the user's device when downloaded; deleting a server copy does not delete the device copy.
- The Privacy & data section lists account-owned datasets and requires a separate confirmation before deleting one; deletion removes its versions, analyses, quality findings, generated report files, and saved dashboard summaries. Users can also permanently delete their account after re-entering their password and account name. Account deletion removes associated database records and server-side files; previously downloaded files remain on the user's device.

## Run the backend locally

Open PowerShell in the repository, then run:

```powershell
cd backend
py -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
```

Set `JWT_SECRET_KEY` and mail settings in `backend/.env`. Keep `DATABASE_URL` consistent with `POSTGRES_DB`, `POSTGRES_USER`, and `POSTGRES_PASSWORD`. Start the local Postgres, Redis, and MinIO services from the repository root:

```powershell
docker compose --env-file backend/.env up -d
```

For a brand-new database, apply all migrations:

```powershell
cd backend
alembic upgrade head
```

For a database that already has the pre-Alembic application schema, first back up the database and confirm it contains all tables and columns represented by `0001_baseline`. Then mark that existing schema as the baseline and apply the `file_size` type change:

```powershell
cd backend
alembic stamp 0001_baseline
alembic upgrade head
```

The baseline is an adoption point for an existing schema; do not run `stamp` on an empty database. New databases should use `alembic upgrade head` directly. After migration setup, start the API:

```powershell
uvicorn app.main:app --reload --port 8000
```

The health endpoint is `http://127.0.0.1:8000/api/Check_Status`; API documentation is at `http://127.0.0.1:8000/docs`.

Analysis runs as a background job. Start Redis with Docker Compose, then keep a Celery worker running in a second activated backend terminal:

```powershell
docker compose --env-file backend/.env up -d redis
cd backend
.\.venv\Scripts\Activate.ps1
celery -A app.celery_app:celery_app worker --loglevel=info --pool=solo
```

The API returns `202 Accepted` and a job ID when analysis is queued. The dashboard polls `GET /api/jobs/{job_id}` and loads the saved analysis after the job reaches `done`. CSV uses pandas chunks; Parquet, Feather and ORC use PyArrow batches. The current readers for other supported formats still load the file through the compatibility parser, so they are not yet memory-streamed.
