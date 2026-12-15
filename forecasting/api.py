"""Read completed Clarkston runs, scoped to an assigned manager and the active environment."""
from collections import defaultdict
from contextlib import asynccontextmanager
import csv
from datetime import date, datetime, timedelta, timezone
import json
from math import isfinite
import os
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.engine import Connection
from starlette.middleware.trustedhost import TrustedHostMiddleware

from backend import auth, db, messaging
from backend.seed import seed_database
from forecasting.recommend import add_sample_staffing

DETROIT = ZoneInfo("America/Detroit")
UTC = timezone.utc


@asynccontextmanager
async def lifespan(_app: FastAPI):
    if db.is_demo():
        seed_database(db.get_engine())
    else:
        # Never seed, migrate or create tables on an externally configured database.
        with db.get_engine().connect() as conn:
            conn.execute(select(db.enterprises.c.id).limit(1))
    yield


app = FastAPI(title="Pita Way Local Forecast", lifespan=lifespan)
app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver", "[::1]"])
app.include_router(auth.router)
app.include_router(messaging.router)
RUN_FIELDS = (
    "run_id", "created_utc", "store_id", "timezone", "input_kind", "training_usable_hours",
    "forecast_start_date", "forecast_end_date_exclusive", "forecast_hours",
)
BASELINE_COLUMNS = ("baseline_sales_usd", "baseline_order_count")
CANDIDATE_COLUMNS = ("candidate_sales_usd", "candidate_order_count")


def require_manager(ctx: auth.Context = Depends(auth.request_context),
                    conn: Connection = Depends(auth.get_conn)) -> None:
    assigned = select(db.user_locations.c.location_id).join(db.locations).where(
        db.user_locations.c.user_id == ctx.user.id,
        db.locations.c.enterprise_id == ctx.enterprise_id,
        db.locations.c.id == "pw-101",
    )
    if (ctx.enterprise_id != "pw" or ctx.user.role not in {"store_manager", "district_manager"}
            or conn.execute(assigned).first() is None):
        raise HTTPException(403, "A manager assigned to Clarkston is required.")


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
        known = [row for row in rows if all(row[key] is not None for key in BASELINE_COLUMNS)]
        complete = len(known) == len(rows)
        days.append({
            "local_date": local_date, "expected_hours": len(rows), "estimated_hours": len(known),
            "forecast_sales_usd": round(sum(row["baseline_sales_usd"] for row in known), 2) if complete else None,
            "forecast_order_count": round(sum(row["baseline_order_count"] for row in known), 2) if complete else None,
            "status": "awaiting_labor_guide" if complete else "incomplete_forecast",
        })
    return days


def available_runs(root: Path, demo: bool) -> dict[date, tuple[Path, dict]]:
    by_week = {}
    kinds = {"synthetic"} if demo else {"azure_sql", "provided_csv"}
    for directory in root.iterdir() if root.is_dir() else ():
        meta, data = directory / "metrics.json", directory / "forecast.csv"
        if (directory.name.startswith(".") or directory.is_symlink() or meta.is_symlink()
                or data.is_symlink() or not meta.is_file() or not data.is_file()):
            continue
        m = json.loads(meta.read_text(encoding="utf-8"))
        if (m["store_id"] != "clarkston" or m["input_kind"] not in kinds or m["timezone"] != DETROIT.key
                or m.get("baseline_model") != "seasonal_average"):
            continue
        key = date.fromisoformat(m["forecast_start_date"])
        if key not in by_week or m["created_utc"] > by_week[key][1]["created_utc"]:
            by_week[key] = (directory, m)
    return by_week


def read_hours(directory: Path, run: dict) -> list[dict]:
    start = date.fromisoformat(run["forecast_start_date"])
    end = start + timedelta(days=7)
    instant = datetime.combine(start, datetime.min.time(), DETROIT).astimezone(UTC)
    stop = datetime.combine(end, datetime.min.time(), DETROIT).astimezone(UTC)
    hours = []
    with (directory / "forecast.csv").open(encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            if (row["store_id"] != run["store_id"] or datetime.fromisoformat(row["hour_start_utc"]) != instant
                    or row["hour_start_local"] != instant.astimezone(DETROIT).isoformat()):
                raise ValueError("Snapshot contains a mismatched store, gap, duplicate or incorrect offset.")
            instant += timedelta(hours=1)
            status = row["prediction_status"]
            if status not in {"closed", "forecast", "no_comparable_history"}:
                raise ValueError("Unknown prediction status.")
            predictions = {key: forecast_value(row[key], status == "no_comparable_history") for key in BASELINE_COLUMNS}
            if status == "closed" and any(predictions.values()):
                raise ValueError("Closed hours require zeros.")
            if status == "no_comparable_history" and any(v is not None for v in predictions.values()):
                raise ValueError("Missing estimates must be blank.")
            hours.append({
                "hour_start_utc": row["hour_start_utc"], "hour_start_local": row["hour_start_local"],
                "comparable_weeks": int(row["comparable_weeks"]),
                "comparable_dates": row["comparable_dates"].split("|") if row.get("comparable_dates") else [],
                "prediction_status": status, **predictions,
                **{key: None for key in CANDIDATE_COLUMNS},
                **{key: forecast_value(row.get(key, ""), True) for key in ("actual_sales_usd", "actual_order_count")},
            })
    if instant != stop or end.isoformat() != run["forecast_end_date_exclusive"] or len(hours) != run["forecast_hours"]:
        raise ValueError("Incomplete forecast week.")
    return hours


def freshness(run: dict, now: datetime) -> list[str]:
    warnings = []
    if date.fromisoformat(run["forecast_end_date_exclusive"]) <= now.astimezone(DETROIT).date():
        warnings.append("Forecast week has ended.")
    if now - datetime.fromisoformat(run["created_utc"]) > timedelta(hours=48):
        warnings.append("Snapshot is over 48 hours old.")
    last = (run.get("ingestion") or {}).get("latest_observation") or run.get("last_training_observation")
    if not last:
        warnings.append("Last observation time is unknown.")
    elif now - datetime.fromisoformat(last) > timedelta(hours=48):
        warnings.append("Latest observation is over 48 hours old.")
    return warnings


@app.get("/api/forecast/latest", dependencies=[Depends(require_manager)])
def latest_forecast(response: Response, week: date | None = None, store: str = "clarkston") -> dict:
    if store != "clarkston":
        raise HTTPException(404, "Only Clarkston is connected.")
    demo = db.is_demo()
    root = Path(os.environ.get("PITA_RUNS_DIR") or (db.ROOT if demo else db.PRIVATE_ROOT) / "runs").expanduser()
    if not demo and (not root.is_absolute() or root.resolve().is_relative_to(db.ROOT)):
        raise HTTPException(503, "Use a private snapshot folder outside the web project.")
    try:
        runs = available_runs(root, demo)
        if not runs or (week and week not in runs):
            raise HTTPException(404, "No seasonal forecast for this week. Run the refresh and retry.")
        directory, metrics = runs[week or max(runs)]
        run = {field: metrics[field] for field in RUN_FIELDS}
        for key in ("candidate_model", "baseline_model", "seasonal_window_weeks", "training_cutoff_utc_exclusive",
                    "last_training_observation", "observed_training_hours", "ingestion"):
            run[key] = metrics.get(key)
        hours = read_hours(directory, run)
        run["warnings"] = freshness(run, datetime.now(UTC))
        days = daily_staffing_inputs(hours)
        guide = add_sample_staffing(days, hours) if demo else None
        backtest = metrics["backtest"]["overall"]
    except (OSError, ValueError, TypeError, KeyError, AttributeError, csv.Error) as error:
        raise HTTPException(500, "Forecast snapshot could not be verified. Regenerate it.") from error
    response.headers["Cache-Control"] = "no-store"
    return {
        "run": run, "hours": hours, "backtest": backtest, "staffing_inputs": days,
        "available_weeks": sorted(runs, reverse=True), "staffing_guide": guide,
    }
