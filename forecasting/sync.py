"""Pull a bounded Clarkston window, validate the Toast export and publish seasonal snapshots."""
import argparse
from contextlib import closing
import csv
from datetime import date, datetime, timedelta
import json
import os
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import time

import pandas as pd

from hourly_data import DEMO_TRADING_HOURS, STORE, TIMEZONE, demo_data, read_history
from prepare_toast import prepare
from report_coverage import report_coverage
from run import execute
from store_hours import OperatingHours

# Bind every filter. Keep the actual store code in the result so the adapter can validate it.
QUERY = """
SELECT LOWER(store), [date], [hour], net_sales, orders, COUNT(*) OVER ()
FROM hourly
WHERE store = ? AND [date] >= ? AND [date] < ?
ORDER BY [date], [hour]
"""
HEADER = ["store_id", "local_date", "local_hour", "sales_usd", "order_count", "export_row_count"]
WINDOW_DAYS = 92   # 8 lookback weeks, 4 backtest weeks and a week for replay
RETRYABLE = {"08S01", "08001", "HYT00", "HYT01", "40001"}


def sample_connection(end: date):
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE hourly (store TEXT, [date] TEXT, [hour] INTEGER, net_sales REAL, orders INTEGER)")
    rows = []
    for row in demo_data(end).itertuples():
        if row.status != "closed":
            hour = pd.Timestamp(row.hour_start).tz_convert(TIMEZONE)
            rows.append((STORE, hour.date().isoformat(), hour.hour, row.sales_usd, row.order_count))
    conn.executemany("INSERT INTO hourly VALUES (?, ?, ?, ?, ?)", rows)
    conn.commit()
    conn.execute("PRAGMA query_only=ON")
    return conn


def azure_connection():
    value = os.environ.get("PITA_AZURE_ODBC", "")
    if not value:
        raise ValueError("Missing PITA_AZURE_ODBC. Supply the approved read-only Toast SQL connection privately.")
    if any(key in value.lower().replace(" ", "") for key in ("encrypt=no", "trustservercertificate=yes")):
        raise ValueError("Require encrypted SQL with certificate verification.")
    try:
        import pyodbc
    except ImportError:
        raise ValueError("Install forecasting/requirements-azure.txt and Microsoft ODBC Driver 18.") from None
    if "ODBC Driver 18 for SQL Server" not in pyodbc.drivers():
        raise ValueError("Microsoft ODBC Driver 18 for SQL Server is missing.")
    conn = pyodbc.connect("Encrypt=yes;TrustServerCertificate=no;ApplicationIntent=ReadOnly;" + value,
                          timeout=10, readonly=True, autocommit=True)
    conn.timeout = 30
    return conn


def fetch(connect, start: date, end: date, pause=time.sleep):
    if not 1 <= (end - start).days <= WINDOW_DAYS:
        raise ValueError("Request 1 to 92 complete local dates.")
    for attempt in range(3):
        try:
            with closing(connect()) as conn:
                cursor = conn.cursor()
                cursor.execute(QUERY, (STORE, start.isoformat(), end.isoformat()))
                rows = cursor.fetchmany(WINDOW_DAYS * 25 + 1)
                if len(rows) > WINDOW_DAYS * 25:
                    raise ValueError("More rows than expected. Check source duplicates.")
                return rows
        except ValueError:
            raise
        except Exception as exc:
            # Driver exception text may include server names, logins or other secrets.
            state = str(exc.args[0]) if exc.args else ""
            if state in RETRYABLE and attempt < 2:
                pause(2 ** attempt)
                continue
            reason = {
                "28000": "Check the approved SQL identity, database access and firewall.",
                "42000": "Check SELECT on hourly and the database firewall.",
                "42S02": "Check the selected database and hourly table.",
                "42S22": "Check the Toast source column names.",
            }.get(state, "Check network access, the SQL driver, and the read-only identity.")
            code = state if state in RETRYABLE | {"28000", "42000", "42S02", "42S22"} else "unknown"
            raise ValueError(f"Source read failed (SQLSTATE {code}). {reason}") from None


def sync(end: date, output: Path, *, demo: bool, calendar: OperatingHours | None = None,
         connect=None) -> list[Path]:
    start = end - timedelta(days=WINDOW_DAYS)
    if not demo and not calendar:
        raise ValueError("Supply verified operating hours and dated exceptions for Azure.")
    if demo:
        calendar = OperatingHours((DEMO_TRADING_HOURS,) * 7, {})
    rows = fetch(connect or ((lambda: sample_connection(end)) if demo else azure_connection), start, end)
    output.mkdir(parents=True, exist_ok=True, mode=0o700)
    with TemporaryDirectory(dir=output, prefix=".source-") as temporary:
        raw, clean = (Path(temporary) / name for name in ("export.csv", "history.csv"))
        with raw.open("w", encoding="utf-8", newline="") as f:
            writer = csv.writer(f)
            writer.writerow(HEADER)
            for store, day, hour, sales, orders, count in rows:
                if isinstance(day, datetime):
                    day = day.date()
                writer.writerow([store, day, hour, sales, orders, count])
        normalized, summary = prepare([raw], set(), calendar)
        if (date.fromisoformat(summary["start_date"]) < start
                or date.fromisoformat(summary["end_date_inclusive"]) >= end):
            raise ValueError("Source returned dates outside the requested window.")
        normalized.to_csv(clean, index=False)
        source, _ = read_history(clean)
        observed = source.index[source.status.isin(["observed", "confirmed_zero"])].tz_convert(TIMEZONE)
        if observed.empty:
            raise ValueError("No usable source observations.")
        coverage = report_coverage(source, start, end)
        ingestion = {
            "source": "synthetic_sqlite" if demo else "azure_sql",
            "window_start": start.isoformat(), "end_exclusive": end.isoformat(),
            "latest_observation": observed[-1].isoformat(), "source_rows": len(rows),
            "observations": len(observed), "skipped_dst_rows": summary["skipped_dst_rows"],
            "usable_hours": coverage["usable_hours"], "unresolved_hours": coverage["unresolved_hours"],
        }
        print(json.dumps(ingestion))
        if (end - observed[-1].date()).days > 1:
            raise ValueError("Stale source. Check the last completed Detroit date and any closures before refreshing.")
        # The sample replays two adjacent Monday starts, with actuals held out after each cutoff.
        monday = end - timedelta(days=end.weekday())
        dates = [monday - timedelta(weeks=1), monday] if demo else [end]
        results = []
        for day in dates:
            result = execute(clean, output, day, 4, demo, "seasonal", 8, calendar, ingestion)
            report = json.loads((result / "metrics.json").read_text())
            print(json.dumps({k: report[k] for k in ("input_kind", "store_id", "forecast_start_date",
                "training_usable_hours", "observed_training_hours", "last_training_observation", "created_utc")}))
            results.append(result)
        return results


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", choices=("demo", "azure"), required=True)
    parser.add_argument("--as-of", type=date.fromisoformat, help="Exclusive local end date. Defaults to today.")
    parser.add_argument("--operating-hours", type=Path, help="Verified hours JSON for Azure.")
    args = parser.parse_args()
    today = datetime.now(TIMEZONE).date()
    end = args.as_of or today
    demo = args.source == "demo"
    root = Path(__file__).resolve().parents[1]
    output = root / "runs" if demo else Path.home() / ".pita-way" / "runs"
    try:
        if not demo:
            if not os.environ.get("PITA_AZURE_ODBC"):
                raise ValueError("Missing PITA_AZURE_ODBC. Use the approved read-only SQL identity.")
            if end > today:
                raise ValueError("Use completed local days only.")
            if os.environ.get("PITA_RUNS_DIR"):
                output = Path(os.environ["PITA_RUNS_DIR"]).expanduser()
            if not output.is_absolute() or output.resolve().is_relative_to(root):
                raise ValueError("Use an absolute private output directory outside this project.")
        calendar = OperatingHours.read(args.operating_hours) if args.operating_hours and not demo else None
        sync(end, output, demo=demo, calendar=calendar)
    except (ValueError, OSError) as error:
        parser.exit(1, f"Refresh stopped: {error}\n")


if __name__ == "__main__":
    main()
