import argparse
from datetime import date, timedelta
import json
from pathlib import Path

import pandas as pd

from hourly_data import STORE, TIMEZONE, USABLE, midnight, read_history


def report_coverage(source: pd.DataFrame, start: date, end: date) -> dict:
    if start >= end:
        raise ValueError("The start date must be earlier than the exclusive end date.")

    hours = pd.date_range(midnight(start), midnight(end), freq="h", inclusive="left")
    timestamps = hours.tz_convert(TIMEZONE)
    status = source["status"].reindex(hours, fill_value="missing")
    days = []
    for day, entries in status.groupby(timestamps.date):
        counts = entries.value_counts()
        unknown = entries.loc[~entries.isin(USABLE)]
        closed = int(counts.get("closed", 0))
        days.append({
            "local_date": day.isoformat(),
            "expected_hours": len(entries),
            "observed_hours": int(counts.get("observed", 0)),
            "confirmed_zero_hours": int(counts.get("confirmed_zero", 0)),
            "closed_hours": closed,
            "missing_hours": int(counts.get("missing", 0)),
            "invalid_hours": int(counts.get("invalid", 0)),
            "complete": unknown.empty,
            "fully_closed": closed == len(entries),
            "unresolved_hour_starts_local": [hour.isoformat() for hour in unknown.index.tz_convert(TIMEZONE)],
        })

    usable = int(status.isin(USABLE).sum())
    complete = sum(day["complete"] for day in days)
    closed_days = sum(day["fully_closed"] for day in days)
    return {
        "store_id": STORE,
        "timezone": TIMEZONE.key,
        "start_date": start.isoformat(),
        "end_date_exclusive": end.isoformat(),
        "expected_hours": len(hours),
        "usable_hours": usable,
        "unresolved_hours": len(hours) - usable,
        "complete_nonclosure_days": complete - closed_days,
        "fully_closed_days": closed_days,
        "incomplete_days": len(days) - complete,
        "days": days,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Audit the local dates in a normalized Clarkston export.")
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--start-date", type=date.fromisoformat)
    parser.add_argument("--end-date", type=date.fromisoformat, help="Exclusive local end date.")
    parser.add_argument("--output", type=Path, help="Write a new UTF-8 JSON file. Defaults to stdout.")
    args = parser.parse_args()
    try:
        source, digest = read_history(args.input)
        dates = source.index.tz_convert(TIMEZONE).date
        start = args.start_date or dates[0]
        end = args.end_date or dates[-1] + timedelta(days=1)
        payload = {"input_sha256": digest, **report_coverage(source, start, end)}
        report = json.dumps(payload, indent=2, allow_nan=False) + "\n"
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            with args.output.open("x", encoding="utf-8") as file:
                file.write(report)
        else:
            print(report, end="")
    except (OSError, ValueError) as error:
        parser.exit(1, f"Coverage report failed: {error}\n")


if __name__ == "__main__":
    main()
