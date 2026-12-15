# Repeat the Clarkston Azure export and coverage check

Use this to refresh the Clarkston hourly data for the model and to list the hours that
are still unresolved. Commands run from the repository root in PowerShell. Keep every
export, hours file and report under the ignored `data/` directory. Do not paste rows,
query results or credentials into chat tools or commits.

## Before you start

- Your IP is on the Azure SQL firewall and you have your own read-only database user.
- The repository is cloned and the virtual environment is set up:

  ```powershell
  py -3.12 -m venv .venv
  .\.venv\Scripts\python.exe -m pip install -r forecasting/requirements-local.txt
  ```

- Pick the date range. The end date is always exclusive. For Aug 7 to Nov 26, 2026 use
  `2026-08-07` and `2026-11-27`.

## 1. Confirm the nightly refresh is current

The `daily-pitaway-data-pull` Function App refreshes the last 14 days every night at 08:00 UTC.
In the Azure SQL Query editor run:

```sql
SELECT MAX(business_date) FROM daily_summary;
```

It should show yesterday. If not, open the Function App, go to Functions, `daily_refresh`,
Invocations and read the failed run. `refresh_now` reruns it on demand.

## 2. Run the source audit in Azure

Open `forecasting/audit_toast_coverage.sql` in the Query editor, set `@start_date` and
`@end_date`, run it, and download the result as CSV to
`data/clarkston_audit_<start>_<end>.csv`. Each row is one date with its missing local hours.

## 3. Export the hourly rows

Open `forecasting/export_toast_hourly.sql`, set the same two dates, run it, and download the
result to `data/clarkston_toast_<start>_<end>.csv`. If the import later reports an incomplete
export, run the query again for smaller ranges that do not overlap, and pass every file.

## 4. Draft the trading hours

```powershell
.\.venv\Scripts\python.exe forecasting/infer_operating_hours.py data/clarkston_toast_<start>_<end>.csv --start-date <start> --end-date <end> --output data/operating_hours_draft_<today>.json
```

The script prints the regular window for each weekday, days with no orders (drafted as
closed), days with orders outside the regular window (widened for that day), and possible
early closings or late openings (not drafted). Toast shows when orders came in, not when the
doors were open, so confirm every line with operations. Edit the draft to match the confirmed
answers, for example `"2026-10-09": [10, 14]` for a confirmed early close, then save it as
`data/operating_hours.json`.

## 5. Prepare the normalized file

```powershell
.\.venv\Scripts\python.exe forecasting/prepare_toast.py data/clarkston_toast_<start>_<end>.csv --operating-hours data/operating_hours.json --output data/clarkston_hourly_<today>.csv
```

If it stops with "Verified hours mark ... closed, but Toast has sales or orders", the hours
file closes an hour that had orders. Fix the window for that date and run again. Outputs are
never overwritten, so use a new file name for each run.

## 6. Run the coverage report

`forecasting/report_coverage.py` is on `work/data-ingestion` until it is merged.

```powershell
.\.venv\Scripts\python.exe forecasting/report_coverage.py --input data/clarkston_hourly_<today>.csv --start-date <start> --end-date <end> --output data/clarkston_coverage_<today>.json
```

Check `unresolved_hours`, `incomplete_days` and `fully_closed_days` at the top. Every
incomplete day lists `unresolved_hour_starts_local`.

## 7. Resolve the gaps

| What the report shows | What to do |
|---|---|
| A whole day missing, no orders | Confirm the closure with operations, then set the date to `null` in `operating_hours.json` |
| The end of a day missing | Confirm the early close, then set that date's window, for example `[10, 14]` |
| Hours missing inside a normal day | Run `refresh_now`, export again and recheck. If still missing, report it as a data gap |
| Missing hours on Nov 1 around 1 AM | The daylight saving change. Leave as is; the importer skips ambiguous local hours |
| Hours missing on the first or last date | The export may not cover that date. Check the export dates |

Repeat steps 5 and 6 after each change. Send the confirmed `operating_hours.json` and the
list of still-unresolved dates and hours to the forecasting owner. Keep the report's
`input_sha256` so the model run can be matched to the exact file.
