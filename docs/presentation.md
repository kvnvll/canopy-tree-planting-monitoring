# CS-26 presentation outline

| Time | Demo and talking points | Feature owner |
| --- | --- | --- |
| 0:00–1:30 | Problem, intended users and the meaning of unaccounted seedlings | Group member pending |
| 1:30–3:00 | Architecture and pipeline diagram, role filtering and persistent storage | Group member pending |
| 3:00–8:00 | Sign in as admin. Add a field monitor and assign Demo Grove 01. Search GBIF in the batch form and install a candidate on a new batch. Sign in as the new monitor, submit a combined-count error, then record a valid visit. Show history and as-of totals. Export the CSV. Sign back in as admin and delete Standalone Demo Site. | Group member pending |
| 8:00–10:00 | Show pip list, run unittest and CLI import, open /pipeline and API collection | Group member pending |
| 10:00–11:30 | Show /compare and explain the two baseline failures | Group member pending |
| 11:30–13:00 | GitHub README, contributor activity and reviewed pull requests after the team supplies them | Group member pending |

Use actual hosted URL after deployment verification. Use credentials set in the environment. Reserve 5–10 minutes separately for questions.

### First-time walkthrough

1. Sign in as Admin. Open **User accounts**, create a Field Monitor and use **Create a site for this monitor**. The form already selects the new monitor. Save and choose **Add planting batch** to carry the site into the batch form.
2. Create a batch of 100 seedlings. Sign in as the new Field Monitor, open the assigned site and its batch, and choose **Record inspection**.
3. Enter 80 alive and 21 dead to show inline validation. Correct dead to 15. Attach a clearly labeled illustrative test photo if using demo material. The saved result shows 5 unaccounted and 80.00% survival.
4. Use **View survival report** from the confirmation. Point out the active as-of date, site and species. Check the exported CSV and print layout.
5. Open **How to use Canopy** to explain unaccounted seedlings and monitoring coverage, then show the Pipeline sample and run results.

### Monitoring workflow add-on

1. As Admin, open **Monitoring settings**, set the interval and threshold, then give a demo batch an interval override.
2. As its assigned Field Monitor, filter **Follow-up** by site and status. Use **Record inspection** to submit counts and attach an inspection photo. Open the batch to show the recalculated due date and photo timeline.
3. As Admin, open the inspection details and choose **Correct inspection**. Enter a reason, save, and review the before/after history. Sign in as the assigned Field Monitor to show that the inspection remains visible while the edit history stays Admin-only.
4. Use an as-of date before a later inspection to show how the historical low-survival flag changes without changing the survival formula.

## Before and after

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

## Rehearsal prompts

Explain why an unmonitored batch is excluded from the survival denominator, how the latest eligible visit is selected, where a duplicate CSV row fails, what happens during a GBIF outage and how a monitor is kept out of another site's records.
