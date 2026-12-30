# Analytical Dashboard Platform: Teaching and Build Guide

This guide is for teaching students how to understand and build an analytical dashboard application like this one. It explains the concepts, the implementation sequence, the data flow, the algorithms, the packages, and how the main ideas map to this repository.

It describes the current code, not an idealized system. In particular, keep the distinctions between **data preparation**, **quality detection**, **descriptive analysis**, **machine-learning classification**, and **chart rendering** clear. They are separate jobs.

## 1. Learning goals

By the end of the lessons, a student should be able to:

1. Explain the browser, API, database, file-storage, and worker responsibilities.
2. Trace an uploaded file from the React UI through FastAPI and into persisted analysis results.
3. Design database entities for users, datasets, versions, jobs, analyses, and quality findings.
4. Validate and parse different tabular file formats.
5. Prepare a safe working copy without changing the user’s source file.
6. Calculate data profiles, distributions, trends, and quality findings.
7. Explain how a Random Forest classifier is prepared, evaluated, and reported.
8. Return chart-ready JSON and render charts accessibly in the browser.
9. Add authentication, ownership checks, dashboard preferences, and reports.
10. Test the important behavior at the service, API, and UI boundaries.

## 2. First explain the system using a familiar analogy

Use a restaurant analogy before showing code:

- The **frontend** is the menu and dining room. It lets the user make choices and see results.
- The **API** is the waiter. It receives a request and routes it to the correct backend work.
- The **services** are the kitchen. They perform preparation and calculations.
- The **database** is the order and inventory ledger. It stores structured records and status.
- **File storage** is the pantry for the original uploaded files and generated documents.
- A **background worker** is a second kitchen station for work that takes too long to do while the waiter is standing there.
- **Redis** is the queue/message broker used to pass work to that station.

Then show the actual architecture:

```text
Browser
  React pages/components
    ├── upload dataset ──multipart request──┐
    ├── load dashboard ──JSON request───────┼──> FastAPI routes
    └── poll job status ────────────────────┘       │
                                                    ├── schemas: validate request/response
                                                    ├── services: read, prepare, analyze
                                                    ├── PostgreSQL: metadata/results/status
                                                    ├── file storage: original/generated files
                                                    └── Celery task ──Redis──> worker
                                                                  │
                                       React renders returned JSON/SVG/CSS
```

In this repository, the React route table is in [frontend/src/App.js](./frontend/src/App.js), the shared request client is in [frontend/src/api/client.js](./frontend/src/api/client.js), the FastAPI setup is in [backend/app/main.py](./backend/app/main.py), and the main processing pipeline is in [backend/app/workers/tasks.py](./backend/app/workers/tasks.py).

## 3. Project structure: how to navigate the code

```text
Analytical-Dashboard-Platform/
├── frontend/
│   ├── package.json
│   └── src/
│       ├── App.js                 Routes and route protection
│       ├── api/                   API client and analysis request helpers
│       ├── components/            Reusable UI, upload, guided comparison
│       ├── layouts/               Shared page frames
│       ├── pages/                 Dashboard, upload, quality, reports, settings
│       └── *.css                  Visual styling
├── backend/
│   ├── requirements.txt
│   └── app/
│       ├── main.py                FastAPI app, startup, route registration
│       ├── api/
│       │   ├── deps.py            Shared dependencies such as auth and DB
│       │   └── routes/            HTTP endpoint handlers
│       ├── core/                  Configuration and security
│       ├── db/                    SQLAlchemy engine/session
│       ├── models/                Database tables and relationships
│       ├── schemas/               Pydantic API contracts
│       ├── services/              Business and analytical logic
│       └── workers/               Celery app and background tasks
├── docker-compose.yml             Local supporting services
└── README.md                      Setup and product notes
```

### Teach the layer boundaries

- A **route** should deal with HTTP: parse parameters, call a service, translate known errors into HTTP errors, return a response.
- A **schema** should define what request/response data is valid. It should not load a dataset or run a model.
- A **service** should implement a reusable operation such as preparing data or finding quality issues.
- A **model** should describe persisted data, not calculate charts.
- A **worker task** should coordinate longer-running backend work and persist its result.
- A **React component** should present data and handle interactions, not reimplement the entire analytical pipeline.

This separation means a quality function can be tested without starting the React app, and the same analysis result can be consumed by a dashboard, report, or API client.

## 4. Data model: teach what is persisted and why

The central entities are:

```text
User 1 ─── many Dataset
Dataset 1 ─── many DatasetVersion
DatasetVersion 1 ─── many Analysis
Dataset 1 ─── many Analysis
Analysis 1 ─── many QualityIssue
Job ─── User + Dataset + DatasetVersion; optionally points to Analysis
Report ─── Dataset + Analysis
```

The code models are in `backend/app/models/`:

- [dataset.py](./backend/app/models/dataset.py): name, owner, file path/type/size, and optional folder metadata.
- [dataset_version.py](./backend/app/models/dataset_version.py): version number, source file path, and known row/column/missing counts.
- [analysis.py](./backend/app/models/analysis.py): JSON analysis result tied to a dataset and a version.
- [job.py](./backend/app/models/job.py): queued/running/done/failed status, progress, error, and optional analysis ID.
- [quality_issue.py](./backend/app/models/quality_issue.py): type, severity, affected rows, description, and structured details.
- [report.py](./backend/app/models/report.py): generated report format and file path.
- [user.py](./backend/app/models/user.py): user/account information.

### Why have dataset versions?

An analysis must correspond to the exact file version that was analyzed. If users later replace or revise a file, keeping a version reference lets the application distinguish old results from new ones. The analysis model therefore stores both a dataset ID and a dataset-version ID.

### Why store results as JSON?

Analysis output contains nested and evolving structures: columns, statistics, histograms, charts, model metrics, warnings, and scope information. The `Analysis.results` JSON column allows this structured payload to be saved as one result object. Pydantic response schemas still define the API shape.

### Why store both metadata and files?

Database rows are good for searching, ownership, relationships, and status. Original datasets and generated PDF/Excel files are binary assets, so this application stores them in file storage and records their paths in the database.

## 5. End-to-end data flow, one request at a time

### Step 1: the frontend displays a route

`frontend/src/App.js` maps URL paths to React pages. The Dashboard is protected; the app checks whether an access/refresh token is present before allowing protected content. `AppLayout` supplies shared page structure.

Teach students that a React route is not a backend endpoint. `/dashboard` is a browser route; `/api/datasets` is an HTTP API route.

### Step 2: the user selects files

The upload modal is [frontend/src/components/DatasetUploadModal.jsx](./frontend/src/components/DatasetUploadModal.jsx). It:

1. Accepts one or more files.
2. Checks extension, empty files, and the client-side size limit for early feedback.
3. Creates a `FormData` object for each selected file.
4. Calls `POST /api/datasets/upload`.
5. Navigates to the Dashboard with IDs for the uploaded datasets.

Client checks improve usability, but they are not security controls. The backend must repeat validation because a client can be modified or bypassed.

### Step 3: FastAPI validates and stores the upload

The upload route is [backend/app/api/routes/datasets.py](./backend/app/api/routes/datasets.py). It:

1. Sanitizes the displayed filename and checks the extension against supported formats.
2. Streams the file into backend storage and enforces the upload-size limit.
3. Reads a small file for preview when the preview-size limit permits it.
4. Creates a `Dataset` and first `DatasetVersion` associated with the current user.
5. Saves the database transaction.
6. Starts the backend analysis job.

The route returns dataset metadata and preview information. It does not send the full original file back to the browser.

### Step 4: a job is queued

The upload route creates a job and calls the Celery task. The analysis route can also start a job explicitly. Job status is stored in the `jobs` table and retrieved through `GET /api/jobs/{job_id}`. That endpoint checks the job belongs to the current user.

Celery configuration is in [backend/app/workers/celery_app.py](./backend/app/workers/celery_app.py). Redis is the broker/backend URL configured by the application.

### Step 5: the worker reads the source

The worker task in [backend/app/workers/tasks.py](./backend/app/workers/tasks.py):

1. Opens a database session.
2. Finds the job, dataset, and version.
3. Resolves the version’s stored file path.
4. Loads the data through `load_analysis_input`.
5. Builds an analysis scope (full dataset versus sample).
6. Prepares a cleaned working DataFrame.
7. Calls `analyze_dataframe`.
8. Calls the quality checker.
9. Persists an `Analysis`, its `QualityIssue` records, and final job status.

If processing fails, it rolls back the incomplete transaction, logs the underlying exception, and marks the job failed with an appropriate user-facing error.

### Step 6: the frontend polls and loads results

The frontend helper in [frontend/src/api/analysis.js](./frontend/src/api/analysis.js) posts a job request, waits, then polls the job endpoint about once per second while its status is `queued` or `running`. On completion, it fetches the analysis. It separately requests quality findings.

### Step 7: React renders the dashboard

The single-dataset dashboard in [frontend/src/pages/Dashboard.js](./frontend/src/pages/Dashboard.js) loads datasets, analysis, quality issues, and saved layout. It uses React state to keep the selected dataset, chart fields, filters, and layout. Components render the backend’s chart-ready values.

### Step 8: the user saves a layout or creates a report

Dashboard layout is separate from analysis. A layout can save the title, visible widgets, chart fields, aggregations, and chart style through the dashboard layout endpoints. Reports are also a separate action: report routes/services produce files from stored analysis data.

## 6. File formats, validation, and safe loading

The format readers are in [backend/app/services/validation_service.py](./backend/app/services/validation_service.py). The project supports CSV, TSV, text, Excel, OpenDocument spreadsheets, JSON/JSONL, XML, Parquet, Feather, ORC, Avro, SAS, SPSS, Stata, DBF, GeoJSON, and SQLite variants.

### Explain format parsing to students

Different file extensions mean different encodings and container formats. A CSV is text with delimiters; XLSX is a zipped workbook; Parquet is a columnar binary format; SQLite is a database file. A robust app chooses a parser appropriate to each format and then maps the parsed result into a common representation—in this case, a pandas DataFrame.

The loader checks that:

- The extension is supported.
- The file is not empty.
- There is at least one data row.
- The dataset has between 1 and 500 columns.
- It has no more than 1,000,000 rows.
- Column names are non-empty and unique after trimming.

For SQLite uploads, the current implementation reads the first user table it finds. For GeoJSON, it extracts feature properties and serializes geometry into a field. Tell students that “supports a format” still requires defining how its internal structure maps to rows and columns.

### Large-file behavior

The analysis input service streams CSV, TSV, TXT, Parquet, and ORC in batches. It caps the retained sample at roughly 50,000 rows and 2,000,000 cells. For supported streaming formats, total row and missing-cell counts are accumulated across batches; detailed distributions, correlations, trends, duplicate checks, and outlier checks can use the retained sample.

Other supported formats are limited to 8 MiB for analysis in the current loader. XLSX/ODS archives receive expanded-size and compression-ratio checks. These are resource-safety limits as well as product limits. Always show the sample scope to users so they do not mistake sample-based metrics for exact full-data metrics.

## 7. Preparation and cleaning, carefully distinguished

Preparation is implemented by [backend/app/services/processing_service.py](./backend/app/services/processing_service.py). The analysis copy is further normalized by `clean_dataframe` in [backend/app/services/analysis_service.py](./backend/app/services/analysis_service.py).

### What happens

1. Copy the DataFrame so the source object is not mutated.
2. Trim surrounding spaces from headers.
3. Reject empty column names or names that become duplicates after trimming/case normalization.
4. Trim text values and replace empty text with missing values.
5. Recognize a defined set of missing markers (`n/a`, `null`, `none`, etc.).
6. Preserve `"NA"` because it may be a valid category.
7. Attempt only unambiguous numeric parsing.
8. Detect likely identifiers by column name and leading-zero values so codes are not destroyed by numeric conversion.
9. Keep mixed numeric/text columns unchanged and report the parseability information.

Numeric parsing handles examples like `1,234.50`, `$12.50`, `30%`, and `(12)` without trying to guess locale-specific ambiguous values. A column is converted to numeric only when every populated value is understood and it is not identifier-like.

### What does not happen

- No general missing-value imputation in the main preparation step.
- No automatic row deletion.
- No automatic duplicate deletion.
- No automatic outlier removal.
- No change to the original uploaded file.

### Teach this distinction

“Cleaning” is often used vaguely. In this project, describe the operations precisely:

- **Normalize:** trim text and standardize known missing markers.
- **Infer:** determine a likely type without destroying ambiguous values.
- **Detect:** report a quality issue.
- **Transform:** make a working analysis representation.
- **Impute/delete:** not part of the main source-preserving preparation behavior.

## 8. Analysis algorithms and how to teach their outputs

The central function is `analyze_dataframe` in `backend/app/services/analysis_service.py`.

### Column type inference

The code checks non-missing values and infers:

1. Boolean when all values resemble `true/false` or `yes/no`.
2. Numeric when all populated values can be parsed as numbers.
3. Datetime when all populated values can be parsed as dates.
4. Categorical otherwise.
5. Empty when there are no populated values.

Then it adds a dashboard-oriented semantic classification. For example, names containing `revenue` may be labeled currency; `rate` may be percentage; `latency` may be duration; `postal_code` may be geographic; `id` may indicate an identifier. These are heuristics, so a name can mislead them.

### Descriptive statistics

For numeric values, the backend calculates:

- Mean: arithmetic average.
- Median: middle value after sorting.
- Minimum and maximum.
- Sum.
- Variance and standard deviation.
- First and third quartiles.

For all columns, it calculates missing counts, missing percentages, distinct counts, and the most frequent values. The response schema is in [backend/app/schemas/analysis.py](./backend/app/schemas/analysis.py).

### Histograms

NumPy creates bins over numeric values; each bin records how many observations fall in its range. A histogram answers “where are values concentrated?” It is not the same as a category chart: categories are named groups, while histogram bins are numeric intervals.

### Correlation

The backend builds a numeric DataFrame and calls pandas correlation. The calculated values describe linear association between numeric columns; they range from -1 to +1 when defined. Correlation is not causation. Also note the current implementation limits which numeric columns participate.

### Trends

When a date column is detected, the backend chooses a numeric measure when available, groups by date periods, and returns a bounded recent series. The aggregation may be sum, mean, or count, depending on the selected measure/column semantics. The frontend can display the trend as bars or an area chart.

### Chart recommendations and insights

Recommendations are deterministic rules, not a generative AI model. For example, a numeric measure plus a categorical field can suggest a bar chart; a numeric field can suggest a histogram; multiple numeric fields can suggest a correlation matrix; dates plus a measure can suggest a trend.

Insight strings are also produced from computed counts/statistics—for example, a record/column overview, missing values, or duplicate rows.

## 9. Data-quality checks and algorithms

The core checker is `find_quality_issues` in [backend/app/services/quality_service.py](./backend/app/services/quality_service.py).

### Missing values

For each column, it counts missing values and computes the percentage of rows affected. The current severity rule marks a column high severity at 50% or above, otherwise medium.

### Duplicate rows

Pandas’ full-row duplicate check identifies how many rows repeat earlier rows. It is a detection result; the rows remain in the dataset.

### Numeric outliers: 1.5 × IQR

For a numeric column with enough values:

```text
Q1  = 25th percentile
Q3  = 75th percentile
IQR = Q3 - Q1
lower fence = Q1 - 1.5 × IQR
upper fence = Q3 + 1.5 × IQR
```

Values outside these fences are flagged. The IQR method is resistant to extreme values compared with a rule based only on mean and standard deviation, but it does not know the business meaning of the field. A valid high sales amount may be a statistical outlier, not a data error.

### Inconsistent numeric values and non-finite numbers

The app can report columns where some populated values parse as numbers and others do not. It also reports positive/negative infinity values because they cannot be used reliably in numeric summaries or charts.

### Quality output

Each issue has an issue type, column (if applicable), severity, affected-row count, human-readable description, and structured details. A quality issue is tied to an analysis ID so it is clear which analysis produced it.

## 10. Classification: two concepts and one ML pipeline

Students often mix up “classifying a column” and “training a classifier.” Teach them separately.

### A. Column classification (heuristic)

This labels the meaning/type of a field: numeric, categorical, boolean, datetime, identifier, currency, percentage, duration, geographic, ordinal, and similar. It guides chart choices and helps avoid treating IDs as useful measures.

### B. Outcome detection

`_detect_target` can use a user-selected target or inspect likely names such as `outcome`, `label`, `target`, `class`, or domain-related words. A candidate target must have an acceptable number of classes and cannot be an identifier. Automatic detection is only a guess; the user should confirm the target is scientifically/business appropriate.

### C. Random Forest evaluation

The optional supervised model is in `build_classification_model` in `backend/app/services/analysis_service.py`. The pipeline is:

1. Select the target and labeled records.
2. Require at least two classes and at least four records in each class.
3. Exclude the target and identifier/empty columns from features. In the guided dashboard, the classifier uses all remaining eligible dataset columns; the one or two topic columns selected for descriptive comparisons do not limit model inputs.
4. For numeric features, impute missing values with the median.
5. For categorical features, impute with the most frequent value and one-hot encode.
6. Use a `ColumnTransformer` so different column types get different preprocessing.
7. Split into training and test partitions using `train_test_split`, with 25% test size, fixed random seed 42, and stratification by target class.
8. Fit a `RandomForestClassifier` with 160 trees, `random_state=42`, balanced class weights, and parallel jobs.
9. Predict on the held-out test data.
10. Return accuracy, weighted and macro precision/recall, confusion matrix, record counts, and grouped feature importance.

### Explain metrics in plain language

- **Accuracy:** fraction of test rows predicted correctly.
- **Precision:** among rows predicted as a class, how many were correct.
- **Recall:** among actual rows in a class, how many were found.
- **Macro average:** calculate each class’s score and treat classes equally.
- **Weighted average:** average class scores weighted by the number of records in each class.
- **Confusion matrix:** table of actual versus predicted classes.
- **Feature importance:** relative importance used by this fitted forest, not a causal explanation.

The train/test split gives a basic internal evaluation, not a guarantee of future performance. Random Forest feature importance can be biased by feature properties and correlated fields. The model is not a deployed prediction endpoint in this project; it reports an evaluation.

### D. Guided comparison is not the same calculation

The guided dashboard lets a user choose an outcome and one or two topic columns. It calculates:

- A **percentage** for a selected categorical/boolean outcome, or
- An **average** for a numeric outcome.

When it has a suitable categorical outcome, it can also produce a classification-model evaluation. The descriptive comparison uses the selected topic columns; the Random Forest evaluation uses all eligible non-identifier columns, and the UI lists those model inputs separately. These are separate outputs. Check for columns recorded after or derived from the outcome to avoid data leakage. Combined topic groups under 30 records are omitted in the guided comparison to reduce interpretation of very small groups.

## 11. Visualization and chart configuration

### Where calculations happen and where drawing happens

- **Backend:** calculates counts, binned values, grouped sums/means, trends, correlations, and chart-ready points.
- **Frontend:** maps those points into React elements, SVG shapes, labels, legends, and CSS.

No separate charting package is listed in `frontend/package.json`; examples of custom SVG/chart components are in [frontend/src/pages/Dashboard.js](./frontend/src/pages/Dashboard.js).

### Main dashboard visuals

- Category breakdown: bar, column, pie, or donut.
- Numeric distribution: histogram.
- Numeric profile: minimum, maximum, mean, median.
- Data quality summary: missing cells, duplicate rows, quality findings.
- Custom X/Y chart: selected dimension, optional measure, aggregation, and chart type.
- Trend: date-period values shown as bars or area.
- Stacked comparison: category plus series plus measure when compatible columns exist.
- Outcome/segment views and classifier output when a usable target is detected.

### Chart types accepted by API contracts

- Manual chart API: bar, line, area, pie, donut, scatter, histogram.
- Axis chart layout: bar or line.
- Category distribution: bar, column, pie, donut.
- Guided comparison schema: bar, column, line, area, pie, donut, circle, table, lollipop, dot, radar, waffle, bubble.

The schema accepting a style does not mean every style works for every dataset. The UI can reject or fall back from styles that are unsuitable—for example, a pie chart with too many groups, or a radial chart with negative values.

### Aggregations

For a measure grouped by dimension, supported operations include:

- `sum`: total the measure per group.
- `average`: mean measure per group.
- `count`: count usable measure records.
- `min`: smallest measure per group.
- `max`: largest measure per group.

If no measure is selected, the chart can count records per group.

### Saving dashboard configuration

The layout API validates fields such as title, visible widgets, chart type, axes, series, and aggregation. A saved layout is a user preference, not part of the underlying analysis. That separation lets students explain why changing colors or chart style should not change analytical values.

## 12. API contracts students should understand

FastAPI route groups are registered in [backend/app/main.py](./backend/app/main.py). The important endpoints include:

| Purpose | Endpoint | What it does |
|---|---|---|
| Upload file | `POST /api/datasets/upload` | Stores a file and creates dataset/version metadata |
| List datasets | `GET /api/datasets` | Lists datasets owned by the signed-in user |
| Dataset details | `GET /api/datasets/{id}` | Returns metadata and preview |
| Start analysis | `POST /api/analysis/datasets/{id}/analysis/jobs` | Creates/starts an analysis job |
| Check job | `GET /api/jobs/{job_id}` | Returns status/progress for an owned job |
| Get analysis | `GET /api/analysis/datasets/{id}/analysis` | Returns latest saved analysis |
| Query with filters | `POST /api/analysis/datasets/{id}/analysis/query` | Reanalyzes filtered data |
| Create manual chart data | `POST /api/analysis/datasets/{id}/analysis/chart` | Returns chart-ready points |
| Guided options | `GET /api/analysis/datasets/{id}/analysis/guided-options` | Returns supported outcome/topic columns |
| Guided dashboard | `POST /api/analysis/datasets/{id}/analysis/guided-dashboard` | Calculates selected comparison |
| Quality findings | `GET /api/quality/datasets/{id}/issues` | Returns latest analysis findings |
| Get/save layout | `GET/PUT /api/dashboard/datasets/{id}/layout` | Loads or persists dashboard configuration |
| Create report | Reports API routes | Creates/records PDF or Excel output |

### Why Pydantic schemas?

Schemas are the API’s contract. They check request types and constraints before the route passes data to the service. They also document the expected output shape. For example, `ManualChartRequest` constrains aggregation and chart style; `AnalysisResults` describes the nested analysis response.

### What should an API route not do?

Avoid putting every detail into the route. A route should not duplicate parser logic, cleaning logic, or model training. It should validate request-level information, enforce ownership/access, call a service, handle expected errors, and return a schema-compatible result.

## 13. Authentication and ownership

The README describes registration, email verification, bearer-token access, password changes, and recovery. Protected API groups in `main.py` depend on `get_current_user`. Dataset and job routes check ownership before returning data. The frontend API client attaches `Authorization: Bearer ...` and has a token-refresh path.

Teach these security principles:

1. Hiding a page in React is not authorization; backend routes must enforce it.
2. Every dataset/report/download lookup must be scoped to the current user.
3. File paths should be resolved through storage helpers, not accepted from arbitrary user input.
4. Never put secrets in frontend code or commit `.env` values.
5. Large file limits must be enforced server-side, even if the UI also warns about them.

## 14. Reports and persistence

The report service consumes stored analysis and creates PDF/Excel files. Report generation is separate from dashboard rendering:

```text
saved analysis JSON ──> report service ──> PDF/Excel file
                                      └──> report metadata in PostgreSQL
```

PDF generation uses ReportLab; Excel generation uses openpyxl. This is useful pedagogically because students see the same saved analysis powering multiple outputs: a web dashboard and downloadable reports.

## 15. How to build a project like this from scratch

Teach the project in increments. Do not start by asking students to write the entire app at once.

### Phase 1 — define the smallest useful behavior

Write down:

- Who uploads a dataset?
- Which formats will the first version support?
- What should the preview show?
- Which statistics are required?
- Which quality issues are detected?
- Which charts are required?
- Are files private to their uploader?
- Are analysis and report generation synchronous or background tasks?

Start with CSV and a single authenticated user flow. Add more formats and features only after the simple path works.

### Phase 2 — create the backend skeleton

1. Create a Python environment and dependency manifest.
2. Add FastAPI and a health endpoint.
3. Add a request-scoped SQLAlchemy session.
4. Create Pydantic request/response schemas.
5. Add route modules and register them from `main.py`.
6. Run Uvicorn and test the health endpoint.

Teach the difference between:

- FastAPI application startup,
- a request,
- a database session,
- a route handler,
- and a service function.

### Phase 3 — define tables before features

Create `User`, `Dataset`, and `DatasetVersion` first. Add foreign keys and ownership. Then add `Job`, `Analysis`, `QualityIssue`, and `Report` as the behavior grows.

Use a migration strategy for production schemas. This repository’s local startup uses SQLAlchemy table creation plus compatibility SQL; students should learn that production database changes normally need explicit migrations and review.

### Phase 4 — implement safe file upload and parsing

1. Accept multipart upload.
2. Allowlist extensions.
3. Enforce server-side size limits.
4. Store under a controlled data directory with generated/validated paths.
5. Parse a small preview.
6. Validate headers and row/column limits.
7. Save dataset metadata and version metadata.
8. Test invalid extension, empty file, malformed content, oversized file, and duplicate/blank headers.

Keep the first iteration CSV-only. Add each parser behind a common `load_dataset_dataframe` interface so the rest of the app works with DataFrames rather than format-specific code.

### Phase 5 — build preparation and profile services

Make independent functions such as:

```text
prepare_dataframe_with_report(data) -> prepared_copy, preparation_report
analyze_dataframe(prepared_data) -> JSON-compatible analysis_result
find_quality_issues(prepared_data) -> issue_list
```

Test each as a unit using tiny DataFrames that expose important cases: whitespace, blank cells, `NA`, `N/A`, currency strings, leading-zero identifiers, partial numeric columns, duplicate rows, and outliers.

Do not silently discard rows or rewrite the source. Store the preparation report so the UI can explain what was normalized.

### Phase 6 — add the analysis response contract

Define a response schema before building the UI. A useful first response could contain:

```json
{
  "row_count": 3,
  "column_count": 2,
  "missing_cells": 1,
  "duplicate_rows": 0,
  "columns": [],
  "insights": [],
  "analysis_scope": {}
}
```

Then add `statistics`, `top_values`, and histogram bins to each column. Make every output JSON serializable: convert NumPy scalar values to regular Python `int`/`float`, and represent undefined values explicitly as null.

### Phase 7 — implement quality checks

Start with missing counts and duplicate rows, then add non-finite values and IQR outliers. Return structured issue records, not only free-form strings. Add severity rules only if they have a defined meaning and can be explained.

### Phase 8 — build the React upload flow

1. Configure route/page structure.
2. Build an upload form using `FormData`.
3. Add a shared API client.
4. Display upload/validation errors.
5. Navigate to the dataset dashboard when upload succeeds.
6. Never assume a successful upload means analysis is complete.

### Phase 9 — build the dashboard using mock JSON first

Render a static mock response before connecting every backend feature. Implement cards and chart components that accept data through props. Keep calculations in the backend where they can be consistently tested; keep rendering in React.

For small projects, SVG bars and histograms may be enough. If students choose a charting library, teach them to compare accessibility, bundle size, licensing, data volume, and maintenance before adding it.

### Phase 10 — add jobs and progress polling

1. Persist the job before enqueueing it.
2. Make task state transitions explicit.
3. Have the worker open and close its own DB session.
4. Store progress and public error text.
5. Poll with a reasonable interval and stop on done/failed.
6. Make tasks safe against duplicate delivery where practical.
7. Provide a clear local-development mode when Redis/worker is unavailable.

### Phase 11 — add classification as an optional feature

Do not begin with a classifier. First ensure types, missing values, categorical encoding, target validation, and evaluation are understood.

For the model pipeline:

1. Confirm a meaningful categorical target.
2. Exclude identifier columns.
3. Separate numeric and categorical features.
4. Impute and encode in a scikit-learn `Pipeline`.
5. Use stratified train/test split.
6. Fit a baseline classifier.
7. Report confusion matrix and class-aware metrics.
8. Explain limitations, sample scope, leakage, imbalance, and reproducibility.

### Phase 12 — add dashboard settings and reports

Persist dashboard layout separately from analysis. Validate that selected axes and measures exist and have compatible inferred types. Generate reports from saved results so a report can be reproduced without recalculating the entire pipeline.

### Phase 13 — test, run, and demonstrate

Use layered tests:

- **Unit tests:** preparation, type inference, statistics, IQR rule, grouping logic.
- **API tests:** upload, ownership, invalid request, analysis lifecycle, quality retrieval.
- **Frontend tests:** upload interaction, loading/error states, chart configuration, rendered result.
- **Integration tests:** PostgreSQL, Redis, worker, API, and file storage working together.

The repository already has backend tests under [backend/tests](./backend/tests) and frontend tests beside pages/components, for example [Dashboard.test.js](./frontend/src/pages/Dashboard.test.js).

## 16. Packages: what each one does

### Frontend

- **React:** component-based UI and state-driven rendering.
- **React DOM:** mounts React in the browser.
- **React Router:** URL routes and page navigation.
- **react-scripts:** Create React App build/test/start scripts.
- **Testing Library:** tests user-visible interactions and rendered output.
- **web-vitals:** browser performance measurements.

### Backend

- **FastAPI:** HTTP routes, dependency injection, OpenAPI docs.
- **Uvicorn:** ASGI server that runs FastAPI.
- **Pydantic:** request/response validation and serialization.
- **SQLAlchemy:** database models, query construction, and sessions.
- **psycopg:** PostgreSQL driver.
- **pandas:** DataFrames, grouping, types, descriptive analysis.
- **NumPy:** histogram and numeric array operations.
- **scikit-learn:** preprocessing pipelines, Random Forest, model evaluation.
- **Celery + Redis:** background task execution and task queue.
- **python-multipart:** multipart form upload parsing.
- **openpyxl, odfpy, pyarrow, fastavro, pyreadstat, xlrd, dbfread:** format-specific readers.
- **ReportLab:** PDF report creation.
- **python-jose:** JWT-related functionality.
- **email-validator:** email address validation.

Students should learn to distinguish a **framework** (FastAPI), a **server** (Uvicorn), a **driver** (psycopg), an **analysis library** (pandas), and a **worker system** (Celery/Redis).

## 17. Local run model

The README describes starting supporting services with Docker Compose, installing backend requirements, starting Uvicorn, and starting a Celery worker. The frontend is started from `frontend/` using its npm script.

Teach students to verify each dependency independently:

1. PostgreSQL accepts a connection.
2. Redis accepts a connection.
3. Backend health endpoint responds.
4. Frontend can reach the backend (CORS origin/API URL correct).
5. Worker connects to Redis and imports task code.
6. Upload, job completion, and result retrieval all work end-to-end.

Keep `.env` and credentials local. Never paste secrets into source code or a class presentation.

## 18. Common student mistakes and the correction

| Mistake | Correct explanation |
|---|---|
| “The frontend analyzes the file.” | The frontend requests results and renders them; the backend performs core analysis. |
| “Cleaning means deleting bad rows.” | Here, preparation is conservative; findings are flagged and the original file is preserved. |
| “Every chart is a machine-learning result.” | Most charts are descriptive aggregations or counts. |
| “The model predicts future data accurately.” | It reports held-out test metrics; future performance is not guaranteed. |
| “Correlation proves cause.” | It measures association, not causation. |
| “Hiding a page protects data.” | Every protected backend endpoint must check authentication and ownership. |
| “The frontend’s max file size is enough.” | The backend must independently enforce size and format limits. |
| “A sample result is an exact full-dataset result.” | Row/missing counts can be exact while detailed metrics are sampled; show scope. |
| “A chart setting changes the analysis.” | Usually it changes presentation; aggregation/field settings may select a different summary. |
| “Every accepted format has identical parsing semantics.” | Each parser maps its source format into a DataFrame and may need format-specific rules. |

## 19. Accuracy notes specific to this repository

1. The README describes upload and dashboard generation as distinct user actions, while the current upload route also starts a backend analysis task. The dashboard can separately request analysis as part of its generation flow. Explain both behaviors rather than claiming upload never initiates analysis.
2. Backend analysis calculates correlation data. The README mentions a correlation heatmap, but the current frontend code does not appear to contain a dedicated heatmap renderer. Verify the running interface before promising that visualization.
3. The guided chart schema accepts 13 chart styles. Schema support does not imply that every style is appropriate for every input; the UI has suitability checks/fallbacks.
4. The project keeps the uploaded source file unchanged. Avoid describing its normal preparation as imputation, deduplication, or outlier removal.
5. The classifier is optional and may be unavailable when the target/features are unsuitable or scikit-learn cannot be imported. The UI must explain why rather than pretending every dataset produces a model.

## 20. A classroom lesson plan

### Lesson 1: architecture and HTTP

Draw browser → API → service → database/storage. Have students label which part owns each responsibility. Demonstrate a health endpoint and one JSON request.

### Lesson 2: upload and persistence

Upload a tiny CSV. Follow the filename from `FormData` to FastAPI `UploadFile`, then to storage path and Dataset/Version rows. Ask why the file itself is not a database row.

### Lesson 3: preparation

Give students a CSV with whitespace, blanks, `N/A`, `NA`, `$1,200`, and `00127`. Predict what should change, run preparation, and compare the source and working copy.

### Lesson 4: profile and quality

Calculate mean/median by hand for a tiny numeric column. Calculate Q1/Q3/IQR and compare the outlier finding. Add a duplicate and a missing value and explain which function finds them.

### Lesson 5: API contract

Inspect the Pydantic schema and sample response. Change one field type in a test request and observe validation. Discuss why frontend validation alone is insufficient.

### Lesson 6: charts

Take a grouped JSON result and render a bar chart. Change chart type without changing point values. Explain the difference between presentation and calculation.

### Lesson 7: classification

Choose a categorical label, exclude the label from features, explain imputation/one-hot encoding/split, then inspect confusion matrix and precision/recall. Ask students to identify possible leakage and class imbalance.

### Lesson 8: background jobs and end-to-end testing

Compare a direct synchronous call with a queued task. Follow job statuses and test both success and failure. Demonstrate how the UI responds to a failed analysis.

## 21. Code-along: build and explain each piece using real code

The earlier sections introduced the concepts. This section is designed for live teaching: open the linked source file, show the excerpt, explain it line by line, and then ask students to reproduce the behavior in a small branch or exercise.

The excerpts below are intentionally focused, not complete files. When a snippet omits surrounding error handling or imports, tell students to use the linked repository file for the full implementation.

### Code lesson 1: a browser route is different from an API route

Open [frontend/src/App.js](./frontend/src/App.js). A simplified route entry looks like:

```jsx
<Routes>
  <Route element={<AppLayout />}>
    <Route
      path="/dashboard"
      element={<ProtectedRoute><Dashboard /></ProtectedRoute>}
    />
  </Route>
</Routes>
```

Explain:

- `<Routes>` selects a React page based on the browser URL.
- `/dashboard` is not a backend API endpoint. It is a client-side route.
- `ProtectedRoute` decides whether to render the page or redirect to login.
- `AppLayout` provides the shared shell around the page.
- `Dashboard` is the React component that loads dashboard data.

The backend routes are registered separately in [backend/app/main.py](./backend/app/main.py):

```python
app.include_router(
    datasets_router,
    prefix="/api/datasets",
    dependencies=[Depends(get_current_user)],
)
app.include_router(
    analysis_router,
    prefix="/api/analysis",
    dependencies=[Depends(get_current_user)],
)
```

Here, `/api/datasets` and `/api/analysis` are API prefixes. The dependency `get_current_user` runs for requests to those route groups and requires an authenticated user.

**Teach it on a whiteboard:** user clicks a link → React Router chooses a page → page calls an API path → FastAPI matches that API path. The page route and API route are two different routing systems.

**Student exercise:** Add a page route called `/help` and a backend health endpoint called `/api/health`. Have students explain why the URL prefixes and responsibilities differ.

### Code lesson 2: the shared API client

Open [frontend/src/api/client.js](./frontend/src/api/client.js). The important request setup is:

```javascript
const headers = new Headers(requestHeaders || {});
const isFormData =
  typeof FormData !== "undefined" &&
  requestOptions.body instanceof FormData;

if (requestOptions.body && !isFormData && !headers.has("Content-Type")) {
  headers.set("Content-Type", "application/json");
}
if (token) {
  headers.set("Authorization", `Bearer ${token}`);
}

const response = await fetch(`${API_BASE_URL}${path}`, {
  ...requestOptions,
  headers,
});
```

Explain each decision:

1. Copy caller-supplied headers so each request can add its own settings.
2. Detect `FormData`. The browser must add the multipart boundary itself; do not force `Content-Type: application/json` onto a file upload.
3. For JSON requests, set the JSON content type.
4. Attach the access token as a bearer token when one is provided.
5. Use `fetch` to make the HTTP call.

The rest of the client parses JSON, displays backend error details, and tries an access-token refresh after an unauthorized response. Centralizing this means each page does not have to reimplement token headers and error parsing.

**Student exercise:** Write `apiRequest("/api/Check_Status")` and show how the function constructs the final URL and response.

### Code lesson 3: upload a file from React

Open [frontend/src/components/DatasetUploadModal.jsx](./frontend/src/components/DatasetUploadModal.jsx). The core upload loop is:

```javascript
for (const selectedFile of files) {
    const formData = new FormData();
    formData.append("file", selectedFile);

    const dataset = await apiRequest("/api/datasets/upload", {
        method: "POST",
        body: formData,
        token: window.localStorage.getItem("adp-access-token"),
    });
    uploaded.push(dataset);
}
```

Teach:

- `FormData` is used because a file is binary content, not a JSON object.
- The field name `"file"` must match the backend `UploadFile = File(...)` parameter.
- `await` means this loop waits for each upload to finish before proceeding to the next file.
- Each successful response contains dataset metadata, not necessarily the complete analysis result.
- Production-quality UI also needs loading, error, and partial-success states; the complete component implements them.

**Live demo:** Open browser devtools → Network → upload a tiny CSV → inspect `POST /api/datasets/upload`, its multipart request, response status, and JSON response.

### Code lesson 4: validate and persist the upload in FastAPI

Open [backend/app/api/routes/datasets.py](./backend/app/api/routes/datasets.py). The upload route receives the file and dependencies:

```python
@router.post("/upload", response_model=DatasetDashboard, status_code=201)
async def upload_dataset(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(get_current_user),
) -> DatasetDashboard:
    original_filename, file_type = _validate_upload_name(file)
    stored_path, file_size = await asyncio.to_thread(
        save_dataset_file_stream,
        file.file,
        file_type,
        MAX_UPLOAD_SIZE,
    )
```

Explain:

- `@router.post` binds a Python function to an HTTP POST.
- `response_model` tells FastAPI the shape to validate and serialize.
- `UploadFile` is the uploaded multipart field.
- `Depends(get_db)` provides a request-scoped database session.
- `Depends(get_current_user)` provides an authenticated user.
- `_validate_upload_name` checks the filename and allowlisted extension.
- `asyncio.to_thread` moves file-stream writing off the async event loop.
- The storage service enforces the server-side limit; the frontend limit alone is not trusted.

The route then builds database records:

```python
dataset = Dataset(
    name=original_filename,
    original_filename=original_filename,
    file_path=str(stored_path),
    file_type=file_type,
    file_size=file_size,
    owner_id=current_user.id,
)
version = DatasetVersion(
    version_number=1,
    file_path=str(stored_path),
)
dataset.versions.append(version)
db.add(dataset)
db.commit()
```

Discuss why the metadata uses `current_user.id`: that establishes ownership. The original source is referenced by a path; the relational database stores searchable metadata and relationships. In the complete route, the transaction is flushed/refreshed to get generated IDs, and if saving metadata fails, cleanup removes the orphaned file.

**Student exercise:** Add an allowlist for only CSV and XLSX. First make it work in the backend; then update the frontend’s accepted file extensions. Ask why both places must be updated.

### Code lesson 5: make a safe analysis copy

Open [backend/app/services/processing_service.py](./backend/app/services/processing_service.py). The preparation function starts with:

```python
prepared = data.copy()
original_headers = [str(column) for column in prepared.columns]
headers = [column.strip() for column in original_headers]

if any(not header for header in headers):
    raise ValueError("Every dataset column needs a non-empty name.")
if len({header.casefold() for header in headers}) != len(headers):
    raise ValueError(
        "Dataset column names must be unique after trimming whitespace."
    )

prepared.columns = headers
```

Explain why the code copies before editing. The input DataFrame is not the uploaded source file, but preserving a working-copy boundary prevents later processing steps from unexpectedly mutating shared data.

The next core step normalizes text and known missing markers:

```python
cleaned = original.map(
    lambda value:
        value.replace("\u00a0", " ").strip()
        if isinstance(value, str)
        else value
)

is_missing = cleaned.map(
    lambda value: isinstance(value, str)
    and value.casefold() in DEFAULT_MISSING_MARKERS
)
prepared[column] = cleaned.mask(is_missing, pd.NA)
```

Explain the pieces:

- `.map(...)` applies a function to values in the column.
- `.strip()` removes leading/trailing whitespace.
- `.casefold()` performs case-insensitive comparison.
- `DEFAULT_MISSING_MARKERS` is an explicit allowlist of strings the app considers missing.
- `.mask(condition, pd.NA)` replaces matching entries with pandas’ missing marker.
- `"NA"` is deliberately not in that marker set because it can be a real category.

Numeric conversion is conservative:

```python
parsed = remaining.map(parse_numeric_value)

if infer_numeric and parsed.notna().all():
    prepared[column] = (
        prepared[column].map(parse_numeric_value).astype("Float64")
    )
    report["numeric_columns"].append(column)
elif parsed.notna().any():
    report["partially_numeric_columns"].append(column)
```

This says: convert the field only if every populated value is parseable. If only some values are numeric, preserve the original values and report the column for review rather than silently dropping the nonnumeric values.

**Board example:**

```text
[" $1,200 ", "$950", "(25)"]  → [1200.0, 950.0, -25.0]
["00127", "00128"]             → keep as identifier-like text
["12", "unknown", "17"]        → keep intact; report partial numeric values
```

**Student exercise:** Add `"not recorded"` to the missing marker set. Write tests that prove `"NA"` is preserved and `"N/A"` becomes missing.

### Code lesson 6: detect missing values, duplicates, and outliers

Open [backend/app/services/quality_service.py](./backend/app/services/quality_service.py). Missing counts use:

```python
missing_count = int(_missing_mask(data[column]).sum())
if missing_count:
    percentage = round(missing_count / len(data) * 100, 2)
```

Boolean masks are arrays of `True`/`False`; summing the mask counts the `True` values. The division converts that count to a percentage of rows.

Duplicate detection uses:

```python
duplicate_count = int(data.duplicated().sum())
```

This counts rows that duplicate earlier rows across the full set of columns. It does not remove them.

The outlier implementation calculates:

```python
first_quartile = float(values.quantile(0.25))
third_quartile = float(values.quantile(0.75))
interquartile_range = third_quartile - first_quartile

lower_bound = first_quartile - 1.5 * interquartile_range
upper_bound = third_quartile + 1.5 * interquartile_range

outlier_mask = ~missing & (
    numeric_series.lt(lower_bound)
    | numeric_series.gt(upper_bound)
).fillna(False)
outlier_count = int(outlier_mask.sum())
```

Explain `~missing` as “not missing,” `|` as OR, and `.lt`/`.gt` as less-than/greater-than. A row is flagged only when it is present and outside one of the two fences. The algorithm is a review signal; domain knowledge decides whether the value is wrong.

**Manual classroom calculation:** Use `[10, 11, 12, 13, 14, 100]`. Find Q1/Q3 using the chosen quantile convention, compute the fences, then compare the result to the code. Warn students that percentile conventions can differ between tools, so tests should use the same library behavior as production.

### Code lesson 7: infer column types and calculate statistics

Open [backend/app/services/analysis_service.py](./backend/app/services/analysis_service.py). The type inference function roughly follows this order:

```python
if values.empty:
    return "empty", None

if lowered.isin({"true", "false", "yes", "no"}).all():
    return "boolean", None

numeric = pd.to_numeric(values, errors="coerce")
if numeric.notna().all():
    return "numeric", numeric

dates = pd.to_datetime(values, errors="coerce", format="mixed", utc=True)
if dates.notna().all():
    return "datetime", None

return "categorical", None
```

Teach that **ordering matters**. The first matching rule wins. An integer-like column named `year` can be numeric at the parser level but is later treated as a calendar dimension for chart selection.

Within `analyze_dataframe`, numeric statistics are produced from the inferred numeric series:

```python
statistics = {
    "mean": round(float(numeric.mean()), 4),
    "median": round(float(numeric.median()), 4),
    "minimum": float(numeric.min()),
    "maximum": float(numeric.max()),
    "sum": round(float(numeric.sum()), 4),
    "variance": round(float(numeric.var()), 4),
    "first_quartile": round(float(numeric.quantile(0.25)), 4),
    "third_quartile": round(float(numeric.quantile(0.75)), 4),
}
```

The method returns regular Python numeric values. This matters because analysis results must be serialized as JSON and stored in PostgreSQL’s JSON field.

The API schema in [backend/app/schemas/analysis.py](./backend/app/schemas/analysis.py) describes column results:

```python
class AnalysisColumn(BaseModel):
    name: str
    inferred_type: str
    classification: str | None = None
    missing_count: int
    missing_percentage: float = 0
    unique_count: int
    statistics: dict[str, float] | None = None
    histogram: list[dict[str, Any]] | None = None
    top_values: list[dict[str, Any]]
```

Explain this as the contract between backend and frontend. If the frontend expects `statistics.mean`, the backend must return that structure or an explicit optional value.

### Code lesson 8: create histogram bins and chart-ready output

Backend histogram calculation:

```python
bin_count = min(10, max(1, int(np.ceil(np.sqrt(len(numeric))))))
counts, edges = np.histogram(
    numeric.to_numpy(dtype=float),
    bins=bin_count,
)
histogram = [
    {
        "start": float(edges[index]),
        "end": float(edges[index + 1]),
        "count": int(count),
    }
    for index, count in enumerate(counts)
]
```

`np.histogram` returns the count in each interval and the interval edges. The response is converted into a list of dictionaries, which can be JSON-serialized and rendered by the browser.

For a manual grouped chart, [build_manual_chart](./backend/app/services/analysis_service.py) validates the chosen fields and groups values:

```python
working = pd.DataFrame({"dimension": dimension_values})
working["measure"] = pd.to_numeric(data[measure], errors="coerce")
grouped = (
    working.dropna(subset=["measure"])
    .groupby("dimension", sort=False)["measure"]
)
aggregations = {
    "sum": grouped.sum,
    "average": grouped.mean,
    "count": grouped.count,
    "min": grouped.min,
    "max": grouped.max,
}
values = aggregations[aggregation]().sort_values(
    ascending=False
).head(50)
```

Walk through one example:

```text
region  sales
East       10
West        7
East        5

group by region + sum:
East → 15
West → 7
```

The backend returns labels and numbers; it does not return a screenshot. That separation is why the same result can be shown as bars, columns, or a table.

### Code lesson 9: train and evaluate the Random Forest

Open `build_classification_model` in [backend/app/services/analysis_service.py](./backend/app/services/analysis_service.py). First, the code checks whether a model can reasonably be attempted:

```python
class_counts = target.value_counts()
if len(class_counts) < 2:
    return {"available": False, "reason": "The target needs at least two classes."}
if class_counts.min() < 4:
    return {
        "available": False,
        "reason": "Each target class needs at least four records for a reliable split.",
    }
```

Then numeric and categorical pipelines are created:

```python
numeric_pipeline = Pipeline([
    ("imputer", SimpleImputer(strategy="median")),
])

categorical_pipeline = Pipeline([
    ("imputer", SimpleImputer(strategy="most_frequent")),
    ("encoder", OneHotEncoder(handle_unknown="ignore")),
])
```

Explain:

- The median imputer fills missing numeric features for the model only.
- The most-frequent imputer fills missing category values for the model only.
- One-hot encoding changes category labels into numeric indicator columns.
- This model-specific imputation does not change the stored source file.
- `handle_unknown="ignore"` allows a category present at prediction/evaluation time but absent during fit to be handled without crashing.

The pipeline then combines preprocessing and model fitting:

```python
model = Pipeline([
    ("preprocessor", preprocessor),
    ("classifier", RandomForestClassifier(
        n_estimators=160,
        random_state=42,
        class_weight="balanced",
        n_jobs=-1,
    )),
])

train_data, test_data, train_target, test_target = train_test_split(
    working,
    target,
    test_size=0.25,
    random_state=42,
    stratify=target,
)
model.fit(train_data, train_target)
predictions = model.predict(test_data)
```

Use the analogy: training data is the practice exam; test data is a held-out exam. `stratify=target` tries to keep class proportions similar in both groups. The fixed random seed makes the split and forest reproducible for the same input/library behavior.

The model is measured with:

```python
accuracy_score(test_target, predictions)
precision_score(..., average="weighted", zero_division=0)
recall_score(..., average="macro", zero_division=0)
confusion_matrix(test_target, predictions, labels=class_counts.index)
```

Ask students why accuracy can be misleading on an imbalanced dataset. Then compare macro precision/recall, weighted precision/recall, and the confusion matrix. Emphasize: this code evaluates a model; it does not promise that future unseen data will have the same performance.

**Student exercise:** Use a tiny labeled dataset, first with too few examples in one class, then with enough. Explain why the first model is unavailable and why a very small test split still makes metrics uncertain.

### Code lesson 10: run the worker pipeline and save results

Open [backend/app/workers/tasks.py](./backend/app/workers/tasks.py). The task’s central flow is:

```python
data = load_analysis_input(path, dataset.file_type or "")
cleaned_dataframe = clean_dataframe(data.dataframe)
results = analyze_dataframe(
    cleaned_dataframe,
    type_overrides=data.type_overrides,
    target_column=target_column,
)
issues = _quality_issues_for_input(cleaned_dataframe, data, analysis_scope)

analysis = Analysis(
    dataset_id=dataset.id,
    dataset_version_id=version.id,
    results=results,
)
db.add(analysis)
db.flush()
db.add_all([
    QualityIssue(dataset_id=dataset.id, analysis_id=analysis.id, **issue)
    for issue in issues
])
job.analysis_id = analysis.id
job.status = "done"
job.progress = 100
db.commit()
```

Read this aloud as a pipeline:

1. Load and prepare the input.
2. Make a cleaned working DataFrame.
3. Calculate analysis output.
4. Calculate quality findings.
5. Create an Analysis row.
6. Flush so the Analysis gets a database ID.
7. Tie each QualityIssue to that ID.
8. Link the job to its analysis.
9. Mark the job complete and commit.

Discuss why the task owns the transaction: analysis and quality issues should be committed consistently. If anything raises an exception, the complete task rolls back and marks the job failed.

**Student exercise:** Draw the job states `queued → running → done` and add a failure path `running → failed`. Explain which code updates each state and which API returns the state to React.

### Code lesson 11: frontend job polling

Open [frontend/src/api/analysis.js](./frontend/src/api/analysis.js):

```javascript
let job = await apiRequest(startJobPath, {
    method: "POST",
    token,
});

onProgress(job);
while (job.status === "queued" || job.status === "running") {
    await delay(1000);
    job = await apiRequest(`/api/jobs/${encodeURIComponent(job.id)}`, {
        token,
    });
    onProgress(job);
}

if (job.status === "failed") {
    throw new Error(job.error || "Analysis failed. Check the file and try again.");
}
```

Explain polling:

- The frontend starts the job and receives its ID/status.
- While the status is active, it waits one second and asks again.
- `onProgress` lets a page update its progress display.
- Failed jobs become a visible error; they are not treated as successful results.
- When done, the helper requests the completed analysis.

Polling is simple but makes repeated requests. Alternatives include server-sent events or WebSockets; those add complexity and are not necessary for a first implementation.

### Code lesson 12: render a bar chart with SVG

The chart component is in [frontend/src/pages/Dashboard.js](./frontend/src/pages/Dashboard.js). It takes backend-provided category counts and scales each bar:

```jsx
const values = column?.top_values || [];
const maximum = Math.max(1, ...values.map((item) => item.count));

return values.map((item) => (
    <div className="dataset-chart-row" key={item.value}>
        <span className="dataset-chart-label">{item.value || "(blank)"}</span>
        <span className="dataset-chart-track">
            <span
                className="dataset-chart-bar"
                style={{ width: `${(item.count / maximum) * 100}%` }}
            />
        </span>
        <strong>{formatValue(item.count)}</strong>
    </div>
));
```

If counts are 20, 10, and 5, the largest width is 100%, then 50%, then 25%. `Math.max(1, ...)` prevents division by zero for empty/all-zero values.

The JSX is the view; CSS supplies colors, height, spacing, and responsive layout. A `key` helps React identify rows when it re-renders. Accessible labels in the full component describe the chart to assistive technology.

### Code lesson 13: chart coordinates and SVG axes

For axis charts, the frontend maps data values into a fixed SVG coordinate range. The `AxisChart` component uses a formula like:

```javascript
const yPosition = (value) =>
    bottom - ((value - minimum) / span) * (bottom - top);
```

Explain the normalization:

1. `value - minimum` expresses how far the value is above the minimum.
2. Divide by `span` to convert it into a fraction between 0 and 1.
3. Multiply by chart height.
4. SVG coordinates grow downward, so subtract from `bottom`.

The backend supplies category/value records. The frontend maps each point to x/y coordinates and creates `<rect>`, `<circle>`, or `<polyline>` elements. This teaches the general principle behind chart libraries without hiding it.

### Code lesson 14: form a guided outcome percentage

Open [backend/app/services/guided_dashboard_service.py](./backend/app/services/guided_dashboard_service.py). The calculation for a categorical outcome is:

```python
records = int(valid_group.sum())
outcome_count = int(
    outcome_values.loc[valid_group].eq(selected_value).sum()
)
value = math.floor((outcome_count * 100 / records * 10) + 0.5) / 10
```

If 18 out of 60 records in a group have the selected answer:

```text
18 / 60 × 100 = 30%
```

For a numeric outcome, the service uses the group’s mean instead. These are grouped summaries—not classifier predictions.

For two selected topics, it combines the two Boolean group masks. Combined groups with fewer than 30 valid records are omitted; the response counts how many were omitted so the UI can disclose the rule.

**Student exercise:** Given outcome `passed = yes/no`, topics `department` and `course_level`, calculate the pass percentage for each department, then for one department/level combination. Identify why the combination could be omitted if its sample size is small.

### Code lesson 15: save a dashboard layout through a schema

Open [backend/app/schemas/dashboard.py](./backend/app/schemas/dashboard.py):

```python
class DashboardLayoutUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(min_length=1, max_length=120)
    visible_widgets: list[DashboardWidget] = Field(min_length=1, max_length=7)
    distribution_chart: Literal["bar", "column", "pie", "donut"] = "bar"
    axis_chart_type: Literal["bar", "line"] = "bar"
    aggregation: Literal["sum", "average", "count", "min", "max"] = "sum"
```

Explain:

- `Literal` is an allowlist of accepted strings.
- `Field` adds constraints such as minimum and maximum lengths.
- `extra="forbid"` rejects unexpected keys rather than silently accepting them.
- Validation prevents a request from asking for a chart or aggregation that the route does not support.
- The dashboard route also checks whether selected columns exist and have compatible inferred types.

The user’s layout is persisted separately from the analysis result. Saving a pie chart choice should not modify a dataset or its computed statistics.

### Code lesson 16: test from small deterministic examples

Use existing tests as examples. The repository has backend tests in `backend/tests/` for cleaning, input loading, analysis, guided dashboards, and reports. The goal is not merely to test that a function returns something; tests should prove the behavior students care about.

Example test design (illustrative):

```python
def test_preparation_preserves_identifier_and_normalizes_missing():
    source = pd.DataFrame({
        "postal_code": ["00127", "00128"],
        "comment": [" n/a ", "NA"],
    })

    prepared, report = prepare_dataframe_with_report(source)

    assert prepared["postal_code"].tolist() == ["00127", "00128"]
    assert pd.isna(prepared.loc[0, "comment"])
    assert prepared.loc[1, "comment"] == "NA"
    assert source.loc[0, "comment"] == " n/a "
```

This test checks three important requirements: the identifier is not converted, the recognized missing marker is normalized, and the original source DataFrame is unchanged.

For the API, test valid upload, unsupported extension, missing auth, and ownership boundaries. For React, test that the upload state changes and errors are visible. For a worker integration test, use a small fixture file and verify the analysis, quality issues, and job status are saved.

## 22. Teacher-led code walkthrough: suggested order

Use one tiny CSV throughout the session:

```csv
department,passed,score,student_id
Science,yes,82,00101
Arts,no,55,00102
Science,yes,91,00103
Arts,,67,00104
Science,yes,1000,00105
```

### Walkthrough A: follow the file

1. Open `DatasetUploadModal.jsx` and point to `FormData`.
2. Open `client.js` and show token and multipart handling.
3. Open `datasets.py` and show extension check, file persistence, and database records.
4. Show the `Dataset` and `DatasetVersion` models.
5. Point to `_start_backend_analysis` and the Celery task dispatch.

Ask students to predict what the browser receives at each step. The browser does not receive a Python DataFrame; it gets a JSON response.

### Walkthrough B: follow one cell through preparation

Trace `student_id = "00101"`:

1. Parser reads a table into a DataFrame.
2. Preparation checks whether the column name or values look like an identifier.
3. Leading zeros are kept, preventing accidental conversion to `101`.
4. The value is not used as a numeric measure.

Trace the blank `passed` cell:

1. It is recognized as missing.
2. Missing counts increment for that column.
3. A quality issue is created.
4. The UI can show the affected count and description.

Trace `score = 1000`:

1. It is numeric.
2. It participates in numeric statistics.
3. It may fall beyond the IQR fences and be flagged.
4. It remains in the data; the program does not decide whether it is an error.

### Walkthrough C: follow an analysis result

Show the response conceptually:

```json
{
  "row_count": 5,
  "column_count": 4,
  "missing_cells": 1,
  "duplicate_rows": 0,
  "columns": [
    {
      "name": "score",
      "inferred_type": "numeric",
      "missing_count": 0,
      "unique_count": 5,
      "statistics": {
        "mean": 259.0,
        "median": 82.0,
        "minimum": 55.0,
        "maximum": 1000.0
      },
      "histogram": []
    }
  ]
}
```

The exact histogram bins depend on NumPy’s bin calculations. The example is illustrative; have students run the current service to see the actual full payload. Follow one result property from calculation to the Pydantic schema to the React component.

### Walkthrough D: follow chart data to SVG

If the backend returns:

```json
[
  {"value": "Science", "count": 3},
  {"value": "Arts", "count": 2}
]
```

The frontend computes `3` as the maximum, so the Science bar is 100% and the Arts bar is roughly 66.7%. The chart is a rendering of counts, not a second analysis.

### Walkthrough E: compare summary and classifier

Use `passed` as the categorical outcome:

- The guided descriptive result calculates the observed “yes” percentage in each department.
- The Random Forest separately tries to learn/predict `passed` from eligible feature columns and evaluates on held-out records.
- `student_id` should not be a feature because it is an identifier.
- `score` may be a feature, but if it was calculated after the pass/fail outcome, it could leak the answer. Students must reason about the real data collection process.

This example has too few rows to make model results meaningful; say that clearly. It is useful for understanding mechanics, not for teaching good model evaluation on a tiny sample.

## 23. When the student asks “how do I implement this?”

Give students this repeatable recipe for each feature:

1. **Write a behavior statement.** Example: “A signed-in user can upload one CSV and see its row and column counts.”
2. **Design the response shape.** Decide what JSON the UI needs.
3. **Define the schema.** Validate requests and responses.
4. **Write a service function.** Keep parsing or calculations outside the route.
5. **Add or update persistence.** Store ownership, status, and results where required.
6. **Create the route.** Authenticate, check ownership, call the service, return data.
7. **Call the route from the frontend.** Reuse the shared API client.
8. **Render loading, success, empty, and error states.**
9. **Write a focused test that fails before the feature exists.**
10. **Run the smallest relevant test before doing an end-to-end demo.**

For example, “show missing cells” breaks down into:

```text
DataFrame
  → service counts null/blank cells
  → analysis result has missing_cells and per-column missing_count
  → Pydantic schema declares those fields
  → API returns JSON
  → Dashboard reads results.missing_cells
  → component renders the count and quality message
  → test verifies the number on a fixture with known blanks
```

This trace is the most important teaching habit: follow a value from input to calculation to storage/API to UI. Avoid explaining files as isolated code dumps.

## 24. Final student summary

The platform is a layered web application. React lets users upload data, select dashboard settings, and view results. FastAPI validates API requests and checks ownership. Services parse and prepare an analysis copy, compute descriptive statistics and quality findings, optionally evaluate a Random Forest classifier, and return structured results. PostgreSQL stores metadata and results; file storage keeps source and generated files; Celery and Redis can move longer analysis work to a worker. React renders the returned chart data using SVG and CSS. Quality findings are for review, classification metrics are evaluation—not a guarantee—and charts show patterns rather than proof of cause.
