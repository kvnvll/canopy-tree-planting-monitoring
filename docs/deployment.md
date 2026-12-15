# Deploy to Render with persistent Neon PostgreSQL

1. Create or identify the group's GitHub repository. This workspace already has its own local Git repository. Confirm `git rev-parse --show-toplevel` points to TreePlanting. Review `git status --short`, check the exclusions below, then configure `origin` with the group's repository URL. Each member should commit their own work on a feature branch, push it, and open a pull request for teammate review. After merging, use the resulting branch for Render. Invite the instructor if the repository is private.
2. In the Neon console choose **New project**, select a nearby region, then open **Connect**. Copy both PostgreSQL URIs with SSL enabled (`sslmode=require`): the pooled URI for app traffic (hostname contains `-pooler`) and the direct URI for schema initialization (no `-pooler`). They must use the same project, branch, database, and role. Keep both private.
3. In Render, choose **New → Blueprint**, connect the specific GitHub repository, and select the branch containing `render.yaml`. Use the Free web plan.
4. Supply `DATABASE_URL` with Neon's pooled URI and `DATABASE_URL_UNPOOLED` with its matching direct URI. Set new, unique `DEMO_ADMIN_PASSWORD` and `DEMO_MONITOR_PASSWORD` values of at least 12 characters each; do not reuse local or exposed credentials. No map tile or Google Maps API key is required for place-name search; searches are sent from the authenticated app server to Nominatim and are limited to Pangasinan. The Blueprint generates `SECRET_KEY` and sets `SESSION_COOKIE_SECURE=1`. Render supplies `PORT`. The start command initializes the schema using the direct URI, then seeds the database only when it has no users, before binding Gunicorn. Startup logs should show seed completion.
5. Open the Render service URL and `/health`. Sign in using `admin01` and `monitor01` with their new environment passwords. Verify the staff signup and assignment workflow, GBIF lookup, report/CSV and pipeline. For database counts, run the query below in Neon SQL Editor.
5. Open the Render service URL and /health. Sign in using admin01 and monitor01 with their environment passwords. Verify the staff signup and assignment workflow, GBIF lookup, report/CSV and pipeline. For database counts, run the query below in Neon SQL Editor.

```sql
SELECT role, COUNT(*) FROM "user" GROUP BY role ORDER BY role;
SELECT 'sites' AS table_name, COUNT(*) FROM site
UNION ALL SELECT 'batches', COUNT(*) FROM batch
UNION ALL SELECT 'visits', COUNT(*) FROM visit;
```

6. Verify the URL in a fresh browser session, then update the README and architecture page with the verified URL. Add it to GitHub About and the group sign-up sheet’s Remarks column. Record any hosting limits encountered during the run.

The seed command creates fictional demo users and records only when the Neon database is empty. Existing records in the local SQLite database are not transferred by deploying; export and migrate them separately if they need to appear in production. Do not copy the local SQLite file to Render.

## Pre-commit exclusions

Run `git check-ignore -v .env .env.local .venv/Scripts/python.exe .runtime instance/trees.sqlite` and review `git diff --cached --name-only` before the first push. Keep real demo passwords, signing keys and database URLs in the environment. Keep the blank `.env.example` in Git.

## Free-tier details

Render publishes 750 free instance hours per month per workspace, spin-down after 15 idle minutes and an ephemeral app filesystem. Free Render Postgres expires after 30 days, so this configuration uses Neon. Neon’s pricing page lists 100 CU-hours per month and 1 GB storage per free project as of December 6, 2026. No hosted quota or cold start was encountered during local verification. [Render free services](https://render.com/docs/free) · [Render deployment guide](https://render.com/docs/your-first-deploy) · [Neon pricing](https://neon.com/pricing)

The live URL and cloud database verification are pending repository and hosting access.

The Blueprint targets a demonstration service. Before a production rollout, provision individual staff credentials, set up sign-in rate limiting at the application or edge, and test backup and restore. Run a staging smoke test with the selected Render branch, Python version, and TLS-enabled database connection. Use dedicated staging credentials and a separate PostgreSQL database for the smoke test. Local PostgreSQL verification does not confirm the Render runtime, cloud database connectivity, or a SQLite-to-PostgreSQL data transfer.

Field uploads persist in PostgreSQL in the `field_photo` table. App startup creates that table when absent. Include the database in the backup plan and verify that an uploaded image survives a restart and remains inaccessible to an unrelated Field Monitor.
