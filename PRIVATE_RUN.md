# Optional private Clarkston refresh

The class demo needs none of these steps. The Azure path requires an approved workstation and has not been validated against the client's live SQL server. Use the demo when presenting in class.

## Verify the upstream source

The team runbook describes a separate Azure Function that refreshes a trailing 14-day period at 08:00 UTC. Confirm its latest successful invocation and the actual Clarkston rows independently. A recent daily summary alone cannot establish hourly freshness. Use an approved read-only source account on the approved network. Inspect the last completed Detroit day in Azure SQL Query Editor with a bounded query.

```sql
DECLARE @end date = CONVERT(date, SYSDATETIMEOFFSET() AT TIME ZONE 'Eastern Standard Time');
SELECT [date], MAX([hour]) AS last_hour, COUNT_BIG(*) AS rows_seen,
       COUNT(DISTINCT [hour]) AS distinct_clock_hours
FROM hourly
WHERE store = N'clarkston'
  AND [date] >= DATEADD(day, -7, @end) AND [date] < @end
GROUP BY [date] ORDER BY [date] DESC;
```

Review `forecasting/audit_toast_coverage.sql` for missing dates and the daily reconciliation. The refresh needs SELECT on the approved `hourly` object only. The optional audit also needs access to the daily summary. Ask for a restricted view or row-level access if broader store access is inappropriate. Never use the source connection as the application's `DATABASE_URL`. The upstream Function and its vendor credentials are outside this project.

## Prepare the private environment

Use the class guide's Python and Node setup, then install Microsoft ODBC Driver 18 for SQL Server and the optional dependency file. The commands below use PowerShell. On Linux or macOS use `.venv/bin/python` and an approved authentication method supported by that platform.

```powershell
.\.venv\Scripts\python.exe -m pip install -r forecasting/requirements-azure.txt
$env:PITA_MODE = "private"
.\.venv\Scripts\python.exe -m backend.setup_manager
```

Run the setup command once. It prompts for the authorized manager's email and a new local password of at least 16 characters. It creates only the local private SQLite account database under the current user's home directory in `.pita-way`. Leave `DATABASE_URL` unset. If a separate application database is deliberately configured instead, it must already have the application schema and assigned individual accounts. The private API does no seeding or migration. The seeded classroom accounts cannot sign into private mode.

Obtain the verified store calendar including exceptions, and save it as `$HOME\.pita-way\operating_hours.json`. The JSON must contain `weekly` with all seven keys `mon` through `sun`. An integer pair such as `[10,21]` means 10 AM through just before 9 PM. A null value means a verified closure. The optional `exceptions` object maps ISO dates to override pairs or null. Those example times are illustrative. Confirm all actual windows with operations before running.

## Fetch and generate

Privately inject `PITA_AZURE_ODBC` in the refresh process using the approved identity. The connection needs the approved server, database, encrypted transport and certificate verification. See the placeholder format in `.env.example`. Environment files are not loaded by Python. Do not paste connection strings into chat, commits, screenshots or shell history.

```powershell
.\.venv\Scripts\python.exe forecasting/sync.py --source azure --operating-hours "$HOME\.pita-way\operating_hours.json"
```

The query binds Clarkston and the last 92 completed Detroit dates. Add `--as-of YYYY-MM-DD` for a prior exclusive end date. Missing or partial hours stay unavailable. The importer rejects duplicates, malformed counts and conflicts with verified hours. It skips ambiguous or nonexistent offset-free clock values and reports the count. Cross-check unresolved hours before using results. A stale final day stops publication, including a fully closed last day that needs manual review. Transient reads retry twice with one- and two-second delays. No remote writes occur.

A successful run prints source counts, the last local observation, training counts, forecast start and generation time. Raw and normalized exports use a temporary directory. The completed seasonal forecast, backtest and metrics are stored under `$HOME\.pita-way\runs`. These outputs contain sensitive data. Limit access to the authorized user. For a different private location use the same absolute `PITA_RUNS_DIR` outside the web project in both the job and API. Each run recomputes seasonal averages and historical validation from the latest input. It does not train or promote a tree model. It creates a new snapshot and leaves previous runs intact.

To display the private result, open a new terminal without source credentials, set `PITA_MODE` to `private` and run the following command.

```powershell
$env:PITA_MODE = "private"
.\.venv\Scripts\python.exe -m uvicorn forecasting.api:app --host 127.0.0.1 --port 8000
```

Start `npm.cmd run dev` in another terminal without source credentials. Visit [the local app](http://127.0.0.1:3000) in a fresh private browser window. Sign in with the local manager account. Confirm Clarkston, **Forecast API**, **Azure SQL snapshot**, the week and the observation time. Compare the API run ID and UTC generation time to the job's metrics. The API reads the completed snapshot. No browser request opens a database connection to Toast. The classroom guide stays disabled for private data. Confirm the client's approved sales basis and full labor rules before enabling real staffing.

## Manual export alternative

Use `forecasting/export_toast_hourly.sql` for bounded, nonoverlapping approved exports. Save them outside the project. In the same private PowerShell session, with new filenames for each export, run the following commands.

```powershell
$folder = "$HOME\.pita-way"
.\.venv\Scripts\python.exe forecasting/prepare_toast.py "$folder\export.csv" --operating-hours "$folder\operating_hours.json" --output "$folder\clean.csv"
.\.venv\Scripts\python.exe forecasting/report_coverage.py --input "$folder\clean.csv" --output "$folder\coverage.json"
.\.venv\Scripts\python.exe forecasting/run.py --output "$folder\runs" --model seasonal --seasonal-weeks 8 run --input "$folder\clean.csv" --operating-hours "$folder\operating_hours.json"
```

These snapshots are labeled **Imported CSV snapshot**. The source query uses hourly net sales before refunds. Verify refund, catering and gift card treatment with operations. A zero needs explicit evidence. Forecasts may have missing estimates when comparable observations are unavailable.
