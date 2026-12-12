# Pita Way Staffing App

## Connected Clarkston preview

From the repository root, start the forecast job and the API in PowerShell.

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r forecasting/requirements-local.txt
.\.venv\Scripts\python.exe forecasting/run.py --model seasonal --seasonal-weeks 8 demo
.\.venv\Scripts\python.exe -m uvicorn forecasting.api:app --host 127.0.0.1 --port 8000
```

Start the frontend in a second PowerShell terminal from the same directory.

```powershell
npm.cmd ci
npm.cmd run dev
```

Open [the Vite app](http://127.0.0.1:3000), sign in with a manager demo account
and the demo password (see [Messaging and enterprises](#messaging-and-enterprises)),
and choose Clarkston. Forecast shows hourly estimates and the past dates used.
Schedule shows the daily forecast inputs for staffing. Incomplete days retain
their coverage counts and have blank totals. Confirmed closures have zero estimates.

For a Toast run, export the Clarkston hourly rows from Azure SQL, normalize
them with `forecasting/prepare_toast.py`, and use `run` with the resulting CSV.
Keep raw exports, normalized data, and forecast snapshots in the ignored
`data/` and `runs/` directories. The local API serves the latest completed run.

With both servers running, check the same endpoint through Vite.

```powershell
Invoke-RestMethod http://127.0.0.1:3000/api/forecast/latest
```

The sample run includes 168 hourly rows and seven days of staffing inputs.
The integration check builds the frontend and tests this request using sample data.

### Team branches

| Branch | Next deliverable |
| --- | --- |
| `work/data-ingestion` | Verified store calendar and a repeatable Azure Toast refresh with coverage checks. |
| `work/staffing-rules` | Turn `staffing_inputs` into labor targets using the approved sales definition and Labor guide. |
| `work/frontend` | Extend the connected Clarkston screens and verify the missing-input states. |
| `work/model-comparison` | Compare seasonal average, XGBoost, and Ridge with the same held-out hours and report coverage. |

Open team pull requests against `integration/clarkston`.

## Messaging and enterprises

The API also serves sign-in and internal messaging for two enterprises, Pita Way and
Hummus and Garlic. Accounts, enterprises, stores and store assignments live in the
database; the browser only shows what the server returns for the signed-in account.

### Run it locally

`forecasting/requirements-local.txt` includes SQLAlchemy and pyodbc. On first start, the
API creates `data/app.db` (SQLite, ignored by git) and seeds it from
[`src/data/org-seed.json`](src/data/org-seed.json). Every employee in the seed gets an
account; named accounts are listed on the sign-in page.

| Variable | Default | Purpose |
| --- | --- | --- |
| `DATABASE_URL` | `data/app.db` (SQLite) | Database to use. See Azure SQL below. |
| `DEMO_PASSWORD` | `PitaWay-demo-2026` | Password given to seeded accounts. Read only when an empty database is seeded. Set your own for any shared database. |
| `SESSION_HOURS` | `12` | Sign-in session length. |
| `AUTH_ALLOW_PASSWORDLESS` | off | `1` lets local demos sign in with an email only. Never set it on a shared server. |

Run the API as a single worker: real-time events are delivered from inside the API process.

### Azure SQL

Install [Microsoft ODBC Driver 18 for SQL Server](https://learn.microsoft.com/sql/connect/odbc/download-odbc-driver-for-sql-server),
create an empty database for the app (not the Toast export database), and set:

```powershell
$env:DATABASE_URL = "mssql+pyodbc://USER:PASSWORD@SERVER.database.windows.net:1433/DATABASE?driver=ODBC+Driver+18+for+SQL+Server&Encrypt=yes&TrustServerCertificate=no"
.\.venv\Scripts\python.exe -m backend.seed
```

`backend.seed` creates the tables and seeds an empty database; it never changes existing
data. Keep the connection string out of the repository. The schema has only been run on
SQLite so far; check the first Azure SQL run before relying on it. Later schema changes
need a migration tool such as Alembic, because `create_all` only adds missing tables.

### Who can message whom

Permissions are checked by the server on every request, from roles and the store
assignments in the database (`backend/access.py`):

| Role | Can start conversations with | Groups |
| --- | --- | --- |
| Crew member, shift lead | Crew, shift leads and store managers at their own stores | No |
| Store manager | Everyone at their stores, and other store managers in the enterprise | Yes |
| District manager | Everyone at their assigned stores, other district managers, administrators | Yes |
| Administrator | Anyone in the active enterprise | Yes |

Anyone in a conversation can reply in it. Each request names an enterprise in the
`X-Enterprise` header; the server rejects enterprises the account isn't assigned to and
filters every query to that enterprise. Administrators can read any conversation in the
active enterprise from the Moderation tab; each one they open is recorded in `audit_log`.

### Test

```powershell
.\.venv\Scripts\python.exe -m pip install -r forecasting/requirements-dev.txt
.\.venv\Scripts\python.exe -m pytest tests
```

## Clarkston demand forecast

This starter forecasts **hourly sales dollars and order counts** for seven local
calendar days. It supports the seasonal-average pilot and experiments with
gradient-boosted trees. It runs locally on a CPU with Python 3.12.

### Run the demo

From the repository root:

```sh
python -m venv .venv
```

In PowerShell, run `.\.venv\Scripts\Activate.ps1`. On macOS/Linux, run `source .venv/bin/activate`. If activation is
blocked on Windows, use `.\.venv\Scripts\python.exe` in place of `python`
in the commands below.

```sh
python -m pip install -r forecasting/requirements.txt
python forecasting/run.py demo
python forecasting/run.py --model seasonal --seasonal-weeks 4 demo
python forecasting/run.py --model seasonal --seasonal-weeks 8 demo
```

The demo uses generated data. Its error scores measure the demo only.

To try the XGBoost candidate on the same sample data:

```sh
python -m pip install -r forecasting/requirements-xgboost.txt
python forecasting/run.py --model xgboost demo
```

The XGBoost package uses the CPU. Set `--model xgboost` before `demo` or
`run`. Each tree-model run compares its candidate against the same prior-week
baseline and records the model in `metrics.json`. Use the same input,
forecast start and fold count when comparing the two candidates.

### Run on approved Clarkston data

Start with [audit_toast_coverage.sql](forecasting/audit_toast_coverage.sql) in the
Azure SQL Query editor. It reports one row per date, including days with no hourly
rows. By default it ends after the latest past date in either Toast source and
covers 28 dates. To repeat an earlier four-week backtest, set `@end_date` to
`forecast_start_date` from that run's `metrics.json`. Save the audit CSV under
the ignored `data/` directory.

Use `missing_local_hours` with verified store hours and the closure calendar to
investigate gaps. The query counts local clock-hour keys from 0 through 23.
Daylight saving transitions need offset-aware reconciliation. Hourly sales
cover usable source rows before refunds. Daily sales come from the Toast daily
summary after refunds and excluding gift-card sales. Confirm the operations
definition before using these totals to judge coverage. `toast_auto_clockouts`
flags days that need a labor review.

Run [export_toast_hourly.sql](forecasting/export_toast_hourly.sql) in the Azure
SQL Query editor using an individual read-only database account. Download the
results as CSV or JSON and save them under the ignored `data/` directory. The
query uses the Toast `hourly` table for the demand targets. The combined `v_store_hour`
view is useful for labor and sales comparisons. Scheduled hours from 7shifts
belong to the staffing stage.

```sh
python forecasting/prepare_toast.py data/clarkston_toast.csv --output data/clarkston_hourly.csv
python forecasting/run.py run --input data/clarkston_hourly.csv
```

If the import reports an incomplete export, run the SQL for smaller,
nonoverlapping date ranges and pass each resulting export as a positional input to
`prepare_toast.py`. The import reports the date range and counts by hour status.
Check that the date range matches the intended export before training. An
existing output file is preserved. Use a new output filename for a new snapshot.

The sales target is the source's hourly net sales before refunds. Confirm the
definition with the team before comparing against totals from another source.
Review unusual days and gift-card activity before agreeing on any adjustments.
The import preserves the source values. Absent hours stay unavailable. For
verified closures, supply an optional local text file with one ISO date per line
using `--closed-dates`. A local source hour that cannot be placed on the UTC
timeline unambiguously is reported and skipped. If only some hours are scored,
read the hourly errors with their coverage. Daily metrics require complete days.

If you already have a normalized hourly CSV, you can run it directly:

```sh
python forecasting/run.py run --input data/clarkston_hourly.csv
```

The default forecast starts at local midnight after the latest usable input
date. Use `--start-date YYYY-MM-DD` after `run` to set the first forecast
day explicitly. Provide data through the preceding local day and check prior-day
coverage in the report. Run the same command with a refreshed export to retrain
and create a new run. Four weekly backtests are the default. Set a different
count with `--folds N` before `run` or `demo`. The earliest training window for
a tree model needs more than four weeks of history and at least 168 usable
hourly rows, so plan for over eight weeks of history with the default settings.

### Run the seasonal-average pilot

Supply verified operating hours for the dates being evaluated and forecasted.
Use local hour buckets in `data/operating_hours.json`. Each pair includes its
starting hour and excludes its ending hour. A dated exception takes precedence
over the weekly setting. Use `null` for a verified closure. This example uses
sample hours.

```json
{
  "weekly": {
    "mon": [10, 21], "tue": [10, 21], "wed": [10, 21], "thu": [10, 21],
    "fri": [10, 22], "sat": [10, 22], "sun": [11, 21]
  },
  "exceptions": {"2027-01-01": null}
}
```

```sh
python forecasting/prepare_toast.py data/clarkston_toast.json --operating-hours data/operating_hours.json --output data/clarkston_hourly.csv
python forecasting/run.py --model seasonal --seasonal-weeks 4 run --input data/clarkston_hourly.csv --operating-hours data/operating_hours.json
```

The importer fills verified closed hours with zeros and flags any sales or
orders that conflict with the calendar. A gap during open hours stays missing.
The pilot averages the same local weekday and hour over the selected window,
including confirmed trading-hour zeros. `comparable_dates` lists the historical
dates used for each prediction. A trading hour with zero matching observations
has a blank prediction. Compare four and eight weeks on earlier evaluation
weeks, then lock the window before scoring the holdout.

### Serve a forecast locally

After a forecast finishes, start FastAPI from the repository root.

```sh
python -m pip install -r forecasting/requirements-local.txt
python -m uvicorn forecasting.api:app --host 127.0.0.1 --port 8000
```

`GET /api/forecast/latest` reads the latest completed snapshot under `runs/`.
Set `PITA_RUNS_DIR` to select a different output directory. The response has the
run metadata, hourly estimates and aggregate backtest coverage and errors.
Use `hour_start_local` for display and `hour_start_utc` as the unique hour key.
Estimates are `null` for hours without comparable history. Seasonal runs also
use `null` for candidate estimates. A forecast of zero has numeric values.
The route returns 404 until a completed run is available.

### Hourly input contract

```csv
store_id,hour_start,sales_usd,order_count,status
clarkston,2026-10-31T12:00:00-04:00,526.43,31,observed
clarkston,2026-10-31T13:00:00-04:00,,,missing
clarkston,2026-10-31T14:00:00-04:00,0,0,confirmed_zero
clarkston,2026-10-31T23:00:00-04:00,0,0,closed
```

- Use one row per real hour and an explicit UTC offset or `Z` on every
  timestamp. Local calendar days use `America/Detroit`. Keep both fall-back
  hours with their distinct offsets.
- Use the team's agreed hourly sales definition and order-count rules
  consistently. Sales may be negative if the agreed definition permits refunds.
  Order counts must be nonnegative integers.
- Only record `closed` or `confirmed_zero` with verified zero sales and orders.
  Leave both targets blank for `missing` or `invalid`. Gaps are treated as
  unavailable. The adapter should preserve the difference between source gaps
  and a confirmed closure when preparing the export.
- Keep approved data, generated runs and vendor credentials outside tracked Git files.

### Read the results

Each run writes a separate directory under `runs/`:

| File | Contents |
| --- | --- |
| `forecast.csv` | Hourly predictions, UTC and local timestamps, and the number of comparable weeks. The seasonal pilot also lists the dates behind each estimate and its prediction status. Fractional predicted orders represent expected demand. |
| `backtest.csv` | Predictions beside observed actuals and input status for the historical test windows. |
| `metrics.json` | Input fingerprint, training cutoff, coverage, and hourly and daily MAE, WAPE and bias overall and per test window. Daily metrics use complete local days only. WAPE is unavailable when actual volume is zero. |
| `model.joblib` | The fitted estimators for a tree-model run. Reproducing their inputs requires the corresponding historical CSV and feature code. |
| `synthetic_input.csv` | The generated input for a demo run. |

Each backtest uses records available before that week's cutoff. Tree-model runs
use a prior-week baseline with a historical median fallback. Their candidates
learn from calendar fields and historical lags. The scores use hours with actuals
and predictions available across the methods included in the run. A seven-day
forecast can contain 167, 168 or 169 hours, depending on daylight saving time.

The starter runs manually and writes forecast results for review. Automatic
refresh, model promotion, Azure storage and staffing recommendations are later
integration steps.
