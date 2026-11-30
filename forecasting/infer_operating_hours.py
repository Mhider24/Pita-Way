"""Draft Clarkston trading hours from a Toast hourly export, for confirmation with operations.

The output is a DRAFT. Toast only shows when orders came in, not when the doors were
open, so confirm the weekly windows and every listed exception with operations before
passing the file to prepare_toast.py as --operating-hours.
"""
import argparse
from datetime import date, timedelta
import json
from pathlib import Path

import pandas as pd

from prepare_toast import read_export
from store_hours import WEEKDAYS

SHARE = 0.2  # an hour is part of the regular window if it had orders on >= 20% of that weekday's open days


def draft_hours(data: pd.DataFrame, start: date, end: date) -> tuple[dict, dict]:
    data = data.assign(
        local_date=pd.to_datetime(data["local_date"], format="%Y-%m-%d").dt.date,
        local_hour=data["local_hour"].astype(int),
        orders=pd.to_numeric(data["order_count"], errors="coerce").fillna(0),
        sales=pd.to_numeric(data["sales_usd"], errors="coerce").fillna(0),
    )
    # Any orders or any sales (refunds and adjustments too), the same test prepare_toast.py uses.
    active = data["orders"].ne(0) | data["sales"].ne(0)
    data = data[(data["local_date"] >= start) & (data["local_date"] < end) & active]
    span = {}
    for day, rows in data.groupby("local_date"):
        span[day] = (int(rows["local_hour"].min()), int(rows["local_hour"].max()) + 1)

    weekly, exceptions, review = {}, {}, {"closed_no_orders": [], "short_days": [], "outside_window": []}
    days = [start + timedelta(days=n) for n in range((end - start).days)]
    for index, name in enumerate(WEEKDAYS):
        open_days = [d for d in days if d.weekday() == index and d in span]
        if not open_days:
            weekly[name] = None
            continue
        firsts = pd.Series([span[d][0] for d in open_days])
        lasts = pd.Series([span[d][1] for d in open_days])
        weekly[name] = [int(firsts.quantile(SHARE, interpolation="lower")),
                        int(lasts.quantile(1 - SHARE, interpolation="higher"))]

    for day in days:
        window = weekly[WEEKDAYS[day.weekday()]]
        if day not in span:
            exceptions[day.isoformat()] = None
            review["closed_no_orders"].append(day.isoformat())
            continue
        first, last = span[day]
        if window is None:
            continue
        if first < window[0] or last > window[1]:
            # Toast has orders outside the regular window (catering, late close). Widen this day
            # so prepare_toast.py does not reject it, and list it for confirmation.
            exceptions[day.isoformat()] = [min(first, window[0]), max(last, window[1])]
            review["outside_window"].append(f"{day.isoformat()}: orders {first}:00-{last}:00, regular {window[0]}:00-{window[1]}:00")
        elif last <= window[1] - 2 or first >= window[0] + 2:
            # Opened late or stopped selling at least 2 hours early. Possible early closing.
            # Not written as an exception until operations confirms it.
            review["short_days"].append(f"{day.isoformat()}: orders {first}:00-{last}:00, regular {window[0]}:00-{window[1]}:00")
    return {"weekly": weekly, "exceptions": exceptions}, review


def main() -> None:
    parser = argparse.ArgumentParser(description="Draft Clarkston trading hours from a Toast hourly export.")
    parser.add_argument("exports", type=Path, nargs="+", help="CSV or JSON files from export_toast_hourly.sql.")
    parser.add_argument("--start-date", type=date.fromisoformat, required=True)
    parser.add_argument("--end-date", type=date.fromisoformat, required=True, help="Exclusive local end date.")
    parser.add_argument("--output", type=Path, required=True, help="New draft operating-hours JSON file.")
    args = parser.parse_args()
    try:
        data = pd.concat([read_export(path) for path in args.exports], ignore_index=True)
        hours, review = draft_hours(data, args.start_date, args.end_date)
        args.output.parent.mkdir(parents=True, exist_ok=True)
        with args.output.open("x", encoding="utf-8") as file:
            file.write(json.dumps(hours, indent=2) + "\n")
    except (OSError, ValueError) as error:
        parser.exit(1, f"Draft failed: {error}\n")
    print(f"Draft written to {args.output}. Confirm with operations before using it.")
    print("Regular windows (first hour, end hour exclusive):")
    for name, window in hours["weekly"].items():
        print(f"  {name}: {'closed' if window is None else f'{window[0]}:00-{window[1]}:00'}")
    print(f"No orders, drafted as closed ({len(review['closed_no_orders'])}): {', '.join(review['closed_no_orders']) or 'none'}")
    print(f"Orders outside the regular window, widened for that day ({len(review['outside_window'])}):")
    for line in review["outside_window"]:
        print("  " + line)
    print(f"Possible early closings or late openings, NOT drafted ({len(review['short_days'])}):")
    for line in review["short_days"]:
        print("  " + line)


if __name__ == "__main__":
    main()
