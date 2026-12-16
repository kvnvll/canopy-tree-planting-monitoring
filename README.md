# 1. Tree Planting Program Monitoring and Survival Rate Report

ELEC4 case study CS-26 tracks planting sites, batches and follow-up inspections for a campus or community program.

**Live URL:** Pending hosting setup. Verified workspace URL: http://127.0.0.1:5050.

## 2. Problem, objectives and intended users

Field reports can double-count seedlings when several observations describe the same planting batch. CS-26 preserves the observations, reports the most recent complete count per batch and identifies gaps in monitoring. Admins oversee all program data and assign monitors. Field Monitors record inspections and report on assigned sites.

## 3. Features and screenshots

- Admin creates Field Monitor accounts, assigns sites and manages planting and inspection records.
- Monitors can view assigned sites and batches, submit a visit or import observations, and view scoped reports.
- **My Account** lets Field Monitors update their username, change their password, and generate a one-time recovery code. Save the code in a safe place and use **Forgot password?** on the sign-in page if needed. Password changes and resets end existing sessions and invalidate the old code. Monitors without a saved code can ask an Admin to reset their password.
- Filters cover date, site and species. Reports offer a survival chart, monthly and yearly species leaders for alive/dead counts, a batch table, inspection history, CSV, and print layout.
- Batch forms offer GBIF candidates with manual entry available.
- Sites, batches, and visits support optional field photos with captions and authorized replacement or removal. Dashboard trend, breakdowns, and activity follow the active report scope.
- Admins can set the program inspection interval and survival threshold in **Monitoring settings**. The initial defaults are **30 days** and **70%**. A batch can override the interval. Blank overrides use the program default.
- **Follow-up** filters the current inspection schedule by site and status. The latest inspection date (or planting date for the first follow-up) anchors the interval. Status uses Asia/Manila dates. The dashboard lists upcoming work and low-survival alerts in scope.
- Admin inspection corrections require a reason. The inspection detail page shows the editor, UTC timestamp, and before/after values to Admins. The batch photo timeline reuses its visit photos in date order.
- [How to use Canopy](http://127.0.0.1:5050/help) explains both workflows and the report terms. On the Admin dashboard, choose **Add planting site**, assign a monitor, then choose **Add planting batch** from the saved site. On the Field Monitor dashboard, open an assigned site, select a batch, and record an inspection. The confirmation shows the saved counts and links to batch history and the filtered report.

The nursery, planting site and sapling examples in `static/images` are original AI-generated illustrations. The interface labels them as illustrative. Staff uploads are displayed separately as field photos. No third-party photo attribution is required.

[Dashboard capture](static/evidence/after-dashboard-desktop.png) · [Phone dashboard](static/evidence/after-dashboard-phone.png) · [Inline validation](static/evidence/after-inspection-desktop.png)

[Redesign screenshot set](static/evidence/redesign/) includes sign-in, dashboard, site and batch detail, inspection entry and survival reports at both viewport sizes.

[Guided workflow screenshots](static/evidence/usability/) include the updated sign-in, both dashboards, inspection entry and survival report at both viewport sizes.

## 4. Tech stack and installed Python modules

Python 3.11+, Flask, Jinja, HTML/CSS, browser JavaScript, SQLAlchemy, SQLite, PostgreSQL and Gunicorn on Render. The browser uses native progress elements with chart data generated in Python.

Pinned modules: Flask 3.1.3, Flask-SQLAlchemy 3.1.1, SQLAlchemy 2.0.48, python-dotenv 1.2.2, psycopg and psycopg-binary 3.3.3, tzdata 2025.3, gunicorn 25.1.0, Pillow 12.2.0, blinker 1.9.0, click 8.5.1, greenlet 3.5.6, itsdangerous 2.2.0, Jinja2 3.1.6, MarkupSafe 3.0.4, packaging 26.4, typing_extensions 4.16.0 and Werkzeug 3.1.9. Playwright is an optional verification tool for screenshot capture. [requirements.txt](requirements.txt)

## 5. Architecture

[Portable architecture page](docs/architecture.html) · App route `/architecture`

```mermaid
flowchart LR
    A["Admin / Field Monitor"] --> B["Local Flask or Render"]
    B --> C["Jinja pages and browser JavaScript"]
    C --> D["Flask routes and Python services"]
    D --> E["SQLite or PostgreSQL"]
    D --> F["GBIF Species API"]
```

## 6. Pipeline

```mermaid
flowchart LR
    A["Acquire CSV"] --> B["Validate"]
    B --> C["Clean"]
    C --> D["Process"]
    D --> E["Store"]
    E --> F["Serve / Visualize"]
    B --> R["Rejected rows and reasons"]
    C --> R
    E --> R
    G["GBIF species search"] --> H["Batch form enrichment"]
    H --> E
```

[Stage inputs, outputs and rejection handling](docs/pipeline.md). Acquire reads the file into numbered rows. Validate checks scope, dates and counts. Clean normalizes notes and removes in-file duplicates. Process creates visit objects and calculates survival. Store saves valid visits. Serve creates the same scoped summary available to the app. Run details are stored in the database.

The Pipeline page generates a sample CSV from the latest saved inspection for each batch accessible to the signed-in user. Re-uploading unchanged rows is safe: they are reported as already imported and do not create duplicates. With no saved inspections, the download contains headers only; add actual field observations before importing. Duplicate batch/date rows within one file and rows that differ from saved counts or notes are still rejected.

## 7. Course topics map

| Topic | Working reference |
| --- | --- |
| Variables, data types, comments, input | `services/rules.py: visit_values` parses intake, `pipeline/run.py: main` accepts CLI arguments, `app.py: sqlite_connection` explains explicit transaction setup |
| Arithmetic +, -, *, / | `services/rules.py: counts` combines observations, `models/__init__.py: Visit.unaccounted` subtracts observations, `services/reports.py: percentage` computes percentages |
| Arithmetic //, %, ** | `scripts/seed.py: seed` distributes groves across fictional zones, rotates species and squares sample stress groups to vary survival |
| Strings and methods | `services/rules.py: text` trims text, `services/gbif.py: search` normalizes queries |
| Selection | `app.py: api_records` chooses per-resource validators and handles create/edit/delete |
| while, for, break, continue | `pipeline/acquire.py: Acquire.run` stops at EOF, `pipeline/validate.py: Validate.run` skips rejected records |
| Lists, tuples, dictionaries | `pipeline/validate.py: Validate.run` collects line/batch/value tuples holding dictionaries |
| Functions, modules and sets | Stage modules in `pipeline/`, `pipeline/clean.py: Clean.run` tracks batch/date keys in a set |
| Exceptions and file I/O | `services/rules.py: RuleError`, `pipeline/acquire.py: Acquire.run`, `pipeline/run.py: main`, `scripts/capture.py: main` cleans up the browser server in finally |
| Recursion | `services/reports.py: totals` combines municipality → barangay → site totals. A site's row list is the leaf case |
| Classes, objects, constructors, instance variables, methods | `pipeline/run.py: ImportContext.__init__` stores per-run input, actor and logs. `ImportContext.reject` records rejection reasons |
| Protected/private naming, inheritance and polymorphism | `pipeline/base.py: PipelineStage` exposes `_context`, keeps `__name` private and calls each subclass's overridden `run` via `execute` |
| Git and GitHub | Repository initialization, feature branches and review process in section 17 |

## 8. REST API

Session login and `X-CSRF-Token` are required for writes. GET `/login` with `Accept: application/json` gives the initial token. POST `/login` with JSON username and password returns the rotated token. Persist the cookie between requests. Validation errors return `{"error":"message"}`; typical statuses are 400 invalid input, 401 signed out, 403 forbidden/CSRF, 404 missing or out of scope, and 409 conflicts.

| Method | Path | Description | Request body | Sample response | Role |
| --- | --- | --- | --- | --- | --- |
| GET | /api/sites, /api/sites/{id} | List or read sites | — | 200 `{"id":1,"name":"Demo Grove 01"}` | Both, scoped |
| POST, PUT | /api/sites, /api/sites/{id} | Create or replace a site | name, municipality, barangay, optional monitor_id, latitude, longitude | 201/200 site object | Admin |
| DELETE | /api/sites/{id} | Remove an unreferenced site | — | 204 | Admin |
| GET | /api/batches, /api/batches/{id} | List or read batches | — | 200 `{"id":1,"planted":63}` | Both, scoped |
| POST, PUT | /api/batches, /api/batches/{id} | Create or replace batch | site_id, species, planted_on, planted, optional scientific_name, gbif_id, remarks | 201/200 batch object | Admin |
| DELETE | /api/batches/{id} | Remove a batch without visits | — | 204 | Admin |
| GET | /api/visits, /api/visits/{id} | List/read visits, optionally filter collection by batch_id | — | 200 `{"id":1,"alive":50,"unaccounted":8}` | Both, scoped |
| POST | /api/visits | Record inspection | batch_id, visited_on, alive, dead, optional notes | 201 visit object | Both, scoped |
| PUT | /api/visits/{id} | Correct inspection and record edit history | Same visit fields as POST, plus required reason | 200 visit object | Admin |
| DELETE | /api/visits/{id} | Remove inspection | — | 204 | Admin |
| GET | /api/survival-reports | As-of report with optional as_of, site_id, species | — | 200 `{"as_of":"2025-02-01","rows":[],"summary":{},"municipalities":{}}` | Both, scoped |
| GET | /api/survival-reports/export.csv | Same report as CSV | — | 200 text/csv | Both, scoped |
| GET | /api/survival-reports/export.xlsx | Formatted spreadsheet report | — | 200 application/vnd.openxmlformats-officedocument.spreadsheetml.sheet | Both, scoped |
| GET | /api/pipeline-runs, /api/pipeline-runs/{id} | Browse import logs | — | 200 `{"id":1,"stages":[],"rejected":[]}` | Both, scoped |
| POST | /api/pipeline-runs | Import visits | multipart file | 201 pipeline run | Both, scoped |
| GET | /api/species?q=Pterocarpus | Scientific-name search | — | 200 `{"results":[{"gbif_id":42,"scientific_name":"Pterocarpus indicus"}]}` | Both |
| GET | /api/users, /api/users/{id} | List or read accounts | — | 200 `[{"id":1,"username":"admin01","role":"admin"}]` | Admin |
| POST | /api/users | Create field monitor | username, password | 201 user object | Admin |
| PUT | /api/users/{id} | Rename a monitor or reset their password | username, optional password | 200 user object | Admin |
| DELETE | /api/users/{id} | Remove an unreferenced monitor | — | 204 | Admin |
| GET | /api/{sites,batches,visits}/{id}/photo | Read a scoped photo, or metadata with meta=1 | — | 200 image/webp or metadata | Both, scoped |
| POST, DELETE | /api/{sites,batches,visits}/{id}/photo | Replace or remove the record's photo | multipart photo and optional caption, or — for DELETE | 200 metadata or 204 | Admin or assigned reporting monitor for own visits |

Collection responses return arrays. Examples omit fields for readability. [REST Client requests](docs/api.http)

The survival report table supports URL-backed search, sorting, and page sizes without changing the report totals, which remain calculated across all eligible records for the selected filters. The report UI downloads a formatted XLSX workbook with readable column widths, styled headers, wrapped text, formatted dates and percentages, and print setup. The CSV endpoint remains available for integrations; CSV files cannot store visual styling or Excel column widths.

## 9. External APIs

GBIF Species API. The Python backend uses keyless `GET /v1/species/search` with q, rank and limit, a five-second timeout and a bounded 15-minute-window cache. Results fill the scientific name and GBIF identifier. Errors and rate limits leave manual entry available. GBIF marks the Species API legacy and directs new integrations to its Taxon API. [Species reference](https://techdocs.gbif.org/en/openapi/v1/species) · [GBIF API overview](https://techdocs.gbif.org/en/openapi/) · [GBIF terms](https://www.gbif.org/terms)

The authenticated **Pangasinan map** shows registered planting sites using saved GPS coordinates and the latest eligible report per batch. It uses Leaflet with OpenStreetMap tiles and an Esri World Street Map fallback, province and municipality boundaries, coordinate validation, and marker clustering. No map API key is required. See [map data and attribution](docs/map-data.md).

## 10. Windows installation and run commands

```powershell
py -3 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe -m pip list
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
# Fill in environment variables as described below before seeding.
.\.venv\Scripts\python.exe -m scripts.seed
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
.\.venv\Scripts\python.exe -m pipeline.run
.\.venv\Scripts\python.exe app.py
```

If `py` is unavailable, run `-m venv .venv` with a full Python 3.11+ installation. The workspace's embedded `.\.runtime\python.exe` can run the installed app directly. The local `.env` uses port 5050 because Windows denied binding port 5000.

## 11. Environment variables

| Variable | Use |
| --- | --- |
| SECRET_KEY | Random signing secret. At least 32 characters when hosted. Local fallback changes on restart |
| DATABASE_URL | Neon TLS PostgreSQL URL. Copy it to the Render environment for hosting or use a Git-ignored `.env.local` for local access to Neon. Leave it unset to use `instance/trees.sqlite`. |
| DATABASE_URL_UNPOOLED | Optional direct Neon PostgreSQL URL for schema setup. Use the URL for the same branch, database and role as `DATABASE_URL`. |
| SESSION_COOKIE_SECURE | 0 locally, 1 with HTTPS hosting |
| DEMO_ADMIN_PASSWORD | Password to hash when creating demo admins, minimum 12 characters |
| DEMO_MONITOR_PASSWORD | Password to hash when creating demo monitors, minimum 12 characters |
| PORT | Local 5000 default, assigned by Render when hosted |

Place-name searches use the authenticated server-side Nominatim endpoint. Search results are approximate; verify the latitude and longitude before saving coordinates.

The app reads environment variables first, then `.env.local`, then `.env`. A local server with Neon configured will read and write that Neon branch.

## 12. Database and seed accounts

```mermaid
erDiagram
    USER o|--o{ SITE : assigned_to
    SITE ||--o{ BATCH : contains
    BATCH o|--o| SEED_BATCH : identifies
    BATCH ||--o{ VISIT : inspected
    USER ||--o{ VISIT : reports
    USER ||--o{ PIPELINE_RUN : imports
```

The seed creates 20 Admins, 20 Field Monitors, 21 sites, 20 batches and 38 visits. On a fresh demo database, `python -m pipeline.run` adds 20 later visits. Re-running exact batch/date/count/note data skips those existing visits without adding duplicates; conflicting values at an existing batch/date remain rejected. The CLI's default input is `data/raw/monitoring.csv`; the Pipeline page separately generates an account-scoped CSV from saved inspections. The seed registry links a stable demo key to each batch and preserves remarks edits. On the first rerun of an older database, the seeder adopts an existing batch if its original grove, species, planting date, and quantity identify it uniquely. If a recognized legacy grove has existing batches but no exact match, resolve the mismatch before reseeding. Set credentials before the first seed. Use `admin01` with DEMO_ADMIN_PASSWORD or `monitor01` with DEMO_MONITOR_PASSWORD. Admins use **Users** to add a monitor and **Sites → Edit** to assign a site. Delete **Standalone Demo Site** in the demo. Site and batch deletion is blocked by references.

App startup adds the separate `field_photo` table to existing databases. Photos are optional, limited to one image per site, batch or visit, and removed with their parent. JPEG, PNG and WebP uploads are capped at 5 MB and 24 megapixels, decoded and re-encoded as WebP with a maximum 1,600-pixel edge. Media is stored in SQLite locally and in the configured PostgreSQL database when hosted.

Startup also creates `program_settings`, `batch_schedule`, and `inspection_edit` in a schema transaction. Existing record tables keep their data and columns. Inspection corrections and history commit together. History belongs to the inspection and is removed if the inspection is deleted. The current program threshold applies to historical reports, which compare it with each batch's latest eligible inspection at the selected date.

Startup adds `login_session` for server-side session revocation. Sessions created before this upgrade require a new sign-in. A sign-in lasts up to 12 hours. Signing out revokes that session, and resetting a Field Monitor password revokes all sessions for that account.

## 13. Testing

Run `python -m unittest discover -s tests -v`. The suite uses isolated SQLite databases, Flask test clients and mocked GBIF responses. It covers scoped permissions and account creation, report weighting and as-of dates, counts and date validation, CRUD conflicts, archive-free deletion, pipeline stage behavior, CSV and GBIF.

[Actual unittest output](docs/test-results.txt) · [Test results screenshot](static/evidence/test-results.png) · [Chrome verification](docs/browser-results.md)

| Pipeline stage | Positive | Negative | Boundary |
| --- | --- | --- | --- |
| Acquire | Reads one line-numbered CSV row | Rejects missing headers | Accepts 5,000 rows and rejects 5,001 |
| Validate | Parses a visit for an assigned batch | Rejects excessive counts and out-of-scope records | Accepts a visit on planting day with 0 alive and 100 dead |
| Clean | Normalizes whitespace in notes | Rejects a repeated batch/date | Keeps two distinct batches with the same date |
| Process | Builds a visit with an 80% rate and the correct reporter | Fails on a broken stage contract with no alive field and writes nothing | Accepts 0% and 100% and handles empty input |
| Store | Persists a valid visit | Rejects a duplicate and preserves the original | Empty input performs no writes |
| Serve / Visualize | Summarizes the latest stored visit | Excludes an unassigned monitored batch | Empty scope returns no rate or coverage |

Tests live in `tests/test_pipeline_stages.py`. The seed regression tests compare the full as-of report before and after editing remarks and rerunning the seeder.

## 14. Deployment

[Render and Neon dashboard steps](docs/deployment.md). The Blueprint starts Gunicorn and seeds persistent PostgreSQL. Published limits include 15-minute Render idle spin-down and 750 free hours per workspace each month. Neon reports 100 CU-hours per project monthly and 1 GB storage. Hosted limits encountered in practice are pending deployment. [Render limits](https://render.com/docs/free) · [Neon pricing](https://neon.com/pricing)

## 15. AI Slop vs. engineered comparison

| Area | First pass | Engineered |
| --- | --- | --- |
| Code structure | Static HTML and a single validator | Flask pages/API, shared rules, stages, models and reports |
| Readability | Compact markup and hard-coded counts | Labeled form, report metrics and field-specific messages |
| Validation | 4 of 6 cases pass | 6 of 6 cases pass, with shared integer and combined-count checks |
| Error handling | Python exception only | Inline form/API errors and CSV rejection reasons |
| Security | Standalone file | Login, hashes, CSRF, server-enforced assignment and admin authorization |
| Accessibility | Heading and single labeled input | Visible focus, labels, skip link, status feedback and scrollable tables |
| Responsiveness | Browser defaults | Responsive cards and horizontally scrollable tables |
| Performance | No server or database work | Bounded GBIF cache and eager-loaded report relationships. No comparative timing benchmark |
| Tests | Shared comparison harness | Same harness plus isolated unit, endpoint and mocked GBIF tests |
| Documentation | Baseline prompt and files | Setup, API table, pipeline, architecture and deployment guide |

[Baseline source](ai-slop/) · [Actual comparison results](docs/comparison-results.txt) · [Presentation outline](docs/presentation.md). The authenticated `/compare` page displays desktop (1440 × 1000) and phone (390 × 844) captures for both versions.

## 16. AI usage disclosure

OpenAI Codex generated the first pass from the supplied single prompt, implemented the engineered application and tests, and ran the documented local verification. Codex used the documents skill to read the instructor guide. The group should disclose further AI work it performs and take responsibility for reviewing and explaining the system.

## 17. Contributors

| Name | GitHub username | Role |
| --- | --- | --- |
| Pending group roster | Pending | Pending individual ownership |

This workspace has a dedicated local repository on `main`. Each member should use their own GitHub account and feature branch, make descriptive commits on the work they personally completed, open a pull request, and ask a teammate to review it before merging. Real contribution and review evidence is pending. Invite the instructor if the repository is private.
