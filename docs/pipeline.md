# Monitoring data pipeline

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

| Stage | Input | Output |
| --- | --- | --- |
| Acquire | UTF-8 CSV file | Header-checked rows with line numbers |
| Validate | Rows and authenticated actor | Authorized batch references and date/count validation using the same rules as the API |
| Clean | Valid visits | Deduplicated keys and normalized notes |
| Process | Clean visits | Domain Visit instances and survival calculations |
| Store | Processed visits | Inserted records and conflict rejections |
| Serve / Visualize | Stored results | Scoped survival summary, dashboard, JSON and CSV |

Each stage records its status, counts, errors and elapsed milliseconds. View the latest in-scope run on /pipeline. Admins can read all runs. Field monitors can read their own runs. GBIF suggestions are an optional source for scientific names and identifiers in batch records. The monitoring CSV itself requires no external call.

Use `data/raw/monitoring.csv` for the successful import and `data/raw/monitoring-rejections.csv` for 20 intentionally invalid observations.
