# Browser verification

Verified December 6, 2026 in Chrome at 1440 × 1000 and 390 × 844 using a freshly seeded temporary SQLite database. Both viewport runs passed.

| Check | Observed result |
| --- | --- |
| Both sizes | Admin login, report as-of filter, 19 of 20 eligible batches monitored on February 1, 2025, CSV download, inline combined-count error, architecture, pipeline and comparison pages |
| Phone | Seeded Field Monitor login and report limited to one assigned batch |
| Desktop | GBIF returned live candidates for Pterocarpus indicus and the selected ID filled the batch form. New batch saved, repeat CSV import showed rejections, standalone site deletion succeeded, new monitor signed in and submitted an inspection after site assignment |
| Local launch | Default port 5000 could not bind on this Windows host. Port 5050 bound successfully, /health returned ok, and /architecture returned HTTP 200 |

The working local SQLite database contains 40 accounts, 21 sites, 20 batches and 58 visits. The default sample import added 20 visits on its first run. Repeating it added no visits. The default report shows 1,150 alive across 1,830 original seedlings in monitored batches (62.84%).

The [capture script](../scripts/capture.py) uses Chrome and optional Python Playwright. The [evidence directory](../static/evidence/) contains both dashboard and inspection views at both sizes and the rendered unittest output.

## Clean Windows setup recheck

On December 6, 2026, a clean source copy used a fresh Python 3.13 virtual environment. Installing the pinned requirements and running `pip check` succeeded. The demo seed created its initial records, and the pipeline CLI imported 20 visits with zero rejections. Starting `app.py` on a temporary loopback port returned HTTP 200 from `/health`.

Chrome verified Admin sign-in, creation of a new Field Monitor, editing a site assignment, deleting the standalone site, saving a batch, signing in as the new monitor, and recording an inspection. The filtered report and downloaded CSV agreed on 100 planted, 80 alive, 15 dead, 5 unaccounted, and 80.00% survival. Sign-in as the seeded Field Monitor also worked. These writes used the clean copy's database.

The updated suite passed 35 tests. It includes positive, negative, and boundary cases for each pipeline stage and a disposable seed regression that preserves batch count, edited remarks, and the as-of report across reseeding. [Actual test output](test-results.txt)

## Photo-rich interface recheck

The redesign passed Chrome checks at 1440 × 1000 and 390 × 844 using a disposable database. The checks covered both roles, site and user search, role filtering, inspection context and live preview, invalid-count feedback, photo preview, save, replacement, removal, and scoped access. A filtered report matched its CSV and kept its filter summary visible in print media. The phone run checked reduced motion, keyboard navigation through the menu, and focus return on Escape.

The production unit suite passed 39 tests. Image tests cover malformed and oversized uploads, CSRF, parent cascades, record permissions, and re-encoding. Browser writes used the disposable database. The existing local database retained 41 accounts, 22 sites, 21 batches, and 59 visits.

[New screenshots](../static/evidence/redesign/) · [Updated test output](test-results.txt)

## Monitoring workflow recheck — December 7, 2026

Chrome passed at 1440 × 1000 and 390 × 844 on a disposable database. The checks covered program settings, a batch interval override, a backdated inspection, an Admin correction with a reason, the recalculated **Due Soon** status, a **65.08%** alert under a **75%** threshold, chronological photos, and access restrictions for history and image downloads. The test uploads used an illustrative image.

The full suite passed 45 tests. Two startups against a copy of the existing SQLite database preserved all original rows. PostgreSQL table definitions were compiled for the PostgreSQL dialect. A running PostgreSQL instance was unavailable for migration testing.

[Monitoring screenshots](../static/evidence/monitoring/) · [Full test output](test-results.txt)

## First-time workflow recheck — December 7, 2026

Before editing, all 11 Admin and nine Field Monitor navigation links opened in Chrome. Both dashboards led with the same action. The upgrade gave each role a different starting view and added links from the saved monitor account to a preselected site assignment, from the saved site to a preselected batch, and from an inspection to the filtered survival report.

Desktop (1440 × 1000) and phone (390 × 844) checks passed on separate disposable databases. Both runs exercised failed sign-in and username retention, an unassigned monitor's empty state, the complete first-time flow, scoped access, invalid counts and retained inputs, print styling, CSV export, photo upload/replacement/removal, low-survival alerts, follow-up dates, Admin correction history, sample download and a mixed-result import. Both runs showed 5 unaccounted and 80.00% survival for 100 planted, 80 alive and 15 dead. They also exercised site, batch, visit and account deletion using disposable records, including blocked deletes with dependencies. A mocked GBIF outage verified manual entry and the retry control.

The full suite passed 47 tests. Local record counts were unchanged. The original comparison baseline images were retained and the corresponding after images were refreshed.

[First-time workflow screenshots](../static/evidence/usability/) · [Full test output](test-results.txt)
