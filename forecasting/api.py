from collections import defaultdict
from contextlib import asynccontextmanager
import csv
import json
from math import isfinite
import os
from pathlib import Path

from fastapi import FastAPI, HTTPException, Response

from backend import auth, messaging
from backend.db import get_engine
from backend.seed import seed_database


@asynccontextmanager
async def lifespan(_app: FastAPI):
    # Creates missing tables and seeds an empty database; never touches existing data.
    seed_database(get_engine())
    yield


app = FastAPI(title="Pita Way Local Forecast", lifespan=lifespan)
app.include_router(auth.router)
app.include_router(messaging.router)
DEFAULT_RUNS_DIR = Path(__file__).resolve().parents[1] / "runs"
RUN_FIELDS = (
    "run_id",
    "created_utc",
    "store_id",
    "timezone",
    "input_kind",
    "training_usable_hours",
    "forecast_start_date",
    "forecast_end_date_exclusive",
    "forecast_hours",
)
BASELINE_COLUMNS = ("baseline_sales_usd", "baseline_order_count")
CANDIDATE_COLUMNS = ("candidate_sales_usd", "candidate_order_count")


def forecast_value(value: str, allow_blank: bool = False) -> float | None:
    if allow_blank and value == "":
        return None
    number = float(value)
    if not isfinite(number):
        raise ValueError("Nonfinite forecast value.")
    return number


def daily_staffing_inputs(hours: list[dict]) -> list[dict]:
    by_date = defaultdict(list)
    for hour in hours:
        by_date[hour["hour_start_local"][:10]].append(hour)

    days = []
    for local_date, rows in sorted(by_date.items()):
        known = [
            row for row in rows
            if row["baseline_sales_usd"] is not None and row["baseline_order_count"] is not None
        ]
        complete = len(known) == len(rows)
        days.append({
            "local_date": local_date,
            "expected_hours": len(rows),
            "estimated_hours": len(known),
            "forecast_sales_usd": round(sum(row["baseline_sales_usd"] for row in known), 2) if complete else None,
            "forecast_order_count": round(sum(row["baseline_order_count"] for row in known), 2) if complete else None,
            "status": "awaiting_labor_guide" if complete else "incomplete_forecast",
        })
    return days


@app.get("/api/forecast/latest")
def latest_forecast(response: Response) -> dict:
    root = Path(os.environ.get("PITA_RUNS_DIR") or DEFAULT_RUNS_DIR)
    try:
        directories = root.iterdir() if root.is_dir() else ()
        run_dir = max(
            (
                directory
                for directory in directories
                if not directory.name.startswith(".")
                and (directory / "metrics.json").is_file()
                and (directory / "forecast.csv").is_file()
            ),
            default=None,
        )
        if run_dir is None:
            raise HTTPException(404, "Run a forecast to create the first local snapshot.")

        metrics = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))
        run = {field: metrics[field] for field in RUN_FIELDS}
        run["candidate_model"] = metrics.get("candidate_model", "sklearn")
        run["baseline_model"] = metrics.get("baseline_model", "nearest_prior_week")
        run["seasonal_window_weeks"] = metrics.get("seasonal_window_weeks")
        run["training_cutoff_utc_exclusive"] = metrics.get("training_cutoff_utc_exclusive")
        hours = []
        with (run_dir / "forecast.csv").open(encoding="utf-8", newline="") as file:
            for row in csv.DictReader(file):
                status = row.get("prediction_status", "forecast")
                allow_blank = status == "no_comparable_history"
                predictions = {
                    key: forecast_value(row[key], allow_blank) for key in BASELINE_COLUMNS
                }
                predictions.update({
                    key: None if run["candidate_model"] is None else forecast_value(row[key])
                    for key in CANDIDATE_COLUMNS
                })
                hours.append({
                    "hour_start_utc": row["hour_start_utc"],
                    "hour_start_local": row["hour_start_local"],
                    "comparable_weeks": int(row["comparable_weeks"]),
                    "comparable_dates": row["comparable_dates"].split("|") if row.get("comparable_dates") else [],
                    "prediction_status": status,
                    **predictions,
                })
        if len(hours) != run["forecast_hours"] or not hours:
            raise ValueError("Forecast row count does not match the run.")
        backtest = metrics["backtest"]["overall"]
    except (OSError, ValueError, TypeError, KeyError) as error:
        raise HTTPException(500, "The latest forecast snapshot could not be read.") from error

    response.headers["Cache-Control"] = "no-store"
    return {
        "run": run,
        "hours": hours,
        "backtest": backtest,
        "staffing_inputs": daily_staffing_inputs(hours),
    }
