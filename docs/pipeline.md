# Monitoring data pipeline

```mermaid
flowchart LR
    A["Acquire: monitoring CSV"] --> B["Validate"]
    B --> C["Clean: normalize notes, drop duplicates"]
    C --> D["Process: Visit records, survival rate"]
    D --> E["Store: configured database"]
    E --> F["Serve: REST API and summary"]
    F --> G["Dashboard, survival report, pipeline run"]
    B --> R["Rejected rows with line and reason"]
    C --> R
    E --> R
```

| Stage | Input | Output |
| --- | --- | --- |
| Acquire | Uploaded UTF-8 CSV | Header-checked rows with source line numbers |
| Validate | Rows and authenticated actor | Authorized batch references and visit date/count validation using the same rules as the API |
| Clean | Valid visits | Normalized notes; duplicate batch/date rows rejected |
| Process | Clean visits | Visit records and survival calculations |
| Store | Processed visits | New visits are saved; exact matches to saved visits are reported as already imported; conflicting rows are rejected |
| Serve / API | Stored visits and run results | Scoped JSON endpoints for visits, pipeline runs, and survival reports |
| Dashboard / reports | Stored monitoring data | Dashboard, survival report, and pipeline run history |

Rows are rejected when their batch is not accessible, dates are invalid or precede planting, alive/dead counts exceed the batch size, duplicates exist in the file, or a visit for the same batch/date has different counts or notes. An exact match to a previously saved visit is skipped and counted as already imported; it does not overwrite or duplicate the visit. Rejections are excluded from accepted visits and retain their CSV line and reason. Each stage records its status, counts, errors, and elapsed milliseconds.

The local database defaults to `instance/trees.sqlite`; hosted deployments use the configured PostgreSQL `DATABASE_URL`. The dashboard and JSON API read the same stored data through their respective routes. Admins can read all pipeline runs, while field monitors can read only their own. The Pipeline page's sample CSV is generated from the latest saved inspection for each batch visible to the signed-in user, making unchanged sample uploads safe to repeat. If there are no saved inspections in that scope, it contains only the required headers. The CLI's default input is `data/raw/monitoring.csv`; `data/raw/monitoring-rejections.csv` contains intentionally invalid observations.
