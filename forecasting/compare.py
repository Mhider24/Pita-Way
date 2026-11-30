import argparse
from datetime import date, datetime, timedelta, timezone
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from threadpoolctl import threadpool_limits

from hourly_data import DEMO_TRADING_HOURS, STORE, TARGETS, TIMEZONE, demo_data, read_history, week_hours
from model import comparable_by_clock, error_metrics, local_clock, new_regressor, scores, seasonal_average
from run import write_csv
from store_hours import OperatingHours

METHODS = ("baseline", "xgboost", "ridge")
BASELINE_WEEKS = 8
RECORDED = {"observed", "confirmed_zero"}


def candidate_features(hours: pd.DatetimeIndex, by_clock: pd.DataFrame) -> pd.DataFrame:
    clock = local_clock(hours)
    inputs = pd.DataFrame({"hour": clock.hour, "weekday": clock.dayofweek}, index=hours)
    lags = [by_clock.reindex(clock - pd.Timedelta(weeks=week)).set_axis(hours) for week in range(1, 9)]
    for target in TARGETS:
        matches = pd.concat([week[target] for week in lags], axis=1, ignore_index=True)
        for window in (4, 8):
            recent = matches.iloc[:, :window]
            inputs[f"{target}_mean_{window}w"] = recent.mean(axis=1)
            inputs[f"{target}_count_{window}w"] = recent.count(axis=1)
    return inputs


def predict_fold(
    hours: pd.DatetimeIndex, history: pd.DataFrame, operating_hours: OperatingHours | None,
) -> pd.DataFrame:
    training = history.loc[history["status"].isin(RECORDED), TARGETS]
    if len(training) < 168:
        raise ValueError("Each candidate training fold needs at least 168 recorded hours.")

    predictions = seasonal_average(hours, history, BASELINE_WEEKS, operating_hours)
    by_clock = comparable_by_clock(history)
    train_inputs = candidate_features(training.index, by_clock)
    forecast_inputs = candidate_features(hours, by_clock)
    closed = predictions["prediction_status"].eq("closed").to_numpy()

    with threadpool_limits(limits=2):
        for target in TARGETS:
            ridge = make_pipeline(
                SimpleImputer(strategy="median", keep_empty_features=True), StandardScaler(), Ridge(alpha=1.0),
            )
            for method, estimator in (("xgboost", new_regressor("xgboost")), ("ridge", ridge)):
                estimator.fit(train_inputs, training[target])
                values = estimator.predict(forecast_inputs)
                if target == "order_count":
                    values = np.maximum(values, 0)
                predictions[f"{method}_{target}"] = np.where(closed, 0.0, values)
    return predictions.replace([np.inf, -np.inf], np.nan)


def demand_errors(rows: pd.DataFrame) -> dict:
    result = {}
    for method in METHODS:
        result[method] = {}
        for target in TARGETS:
            actual = rows[target]
            estimate = rows[f"{method}_{target}"]
            shortfall = (actual - estimate).clip(lower=0)
            result[method][target] = {
                **error_metrics(actual, estimate),
                "underforecast_hours": int(shortfall.gt(0).sum()),
                "total_underforecast": round(float(shortfall.sum()), 4),
            }
    return result


def coverage_scores(rows: pd.DataFrame, peak_hours: tuple[int, ...] = ()) -> dict:
    report = scores(rows, METHODS)
    recorded = rows["status"].isin(RECORDED)
    common = rows.loc[recorded & rows["scored"]]
    local_dates = local_clock(rows.index).date
    report["recorded_nonclosure_hours"] = int(recorded.sum())
    report["scored_nonclosure_hours"] = len(common)
    report["scored_open_days"] = int((rows["scored"].groupby(local_dates).all() & recorded.groupby(local_dates).any()).sum())
    for method, targets in demand_errors(common).items():
        for target, metrics in targets.items():
            report["methods"][method][target]["recorded_hourly"] = metrics
    if peak_hours:
        in_peak = local_clock(rows.index).hour.isin(peak_hours)
        scored_peaks = rows.loc[in_peak & recorded & rows["scored"]]
        report["peak_hours"] = {
            "local_hour_starts": list(peak_hours),
            "recorded_hours": int((in_peak & recorded).sum()),
            "scored_hours": len(scored_peaks),
            "methods": demand_errors(scored_peaks),
        }
    return report


def evaluate(
    source: pd.DataFrame, holdout_end: date, folds: int, operating_hours: OperatingHours | None,
    peak_hours: tuple[int, ...] = (),
) -> tuple[pd.DataFrame, dict]:
    estimates = [f"{method}_{target}" for method in METHODS for target in TARGETS]
    results = []
    windows = []
    for weeks in range(folds, 0, -1):
        start = holdout_end - timedelta(weeks=weeks)
        hours = week_hours(start)
        history = source.loc[source.index < hours[0]]
        window = predict_fold(hours, history, operating_hours).join(source.reindex(hours))
        window["status"] = window["status"].fillna("omitted")
        window["scored"] = window[[*TARGETS, *estimates]].notna().all(axis=1)
        window.insert(0, "forecast_start_local_date", start.isoformat())
        results.append(window)
        windows.append({
            "start_date": start.isoformat(),
            "training_cutoff_utc_exclusive": hours[0].isoformat(),
            **coverage_scores(window, peak_hours),
        })

    rows = pd.concat(results)
    overall = coverage_scores(rows, peak_hours)
    if not overall["scored_nonclosure_hours"]:
        raise ValueError("The holdout has no recorded hours with estimates from all three methods.")
    common = rows.loc[rows["status"].isin(RECORDED) & rows["scored"]]
    overall["by_local_hour"] = [
        {"local_hour": int(hour), "scored_hours": len(group), "methods": demand_errors(group)}
        for hour, group in common.groupby(local_clock(common.index).hour)
    ]
    return rows, {"overall": overall, "windows": windows}


def save_comparison(output: Path, rows: pd.DataFrame, report: dict) -> Path:
    identifier = f"{datetime.now(timezone.utc):%Y%m%dT%H%M%SZ}-{uuid4().hex[:10]}"
    output.mkdir(parents=True, exist_ok=True)
    final = output / identifier
    with TemporaryDirectory(prefix=".staging-", dir=output) as temporary:
        staging = Path(temporary) / identifier
        staging.mkdir()
        write_csv(rows, staging / "backtest.csv")
        (staging / "metrics.json").write_text(
            json.dumps(report, indent=2, allow_nan=False) + "\n", encoding="utf-8",
        )
        staging.rename(final)
    return final


def parse_peak_hours(value: str) -> tuple[int, ...]:
    try:
        hours = tuple(sorted({int(hour) for hour in value.split(",")}))
    except ValueError as error:
        raise argparse.ArgumentTypeError("Enter a comma-separated list of local hours from 0 to 23.") from error
    if not all(0 <= hour <= 23 for hour in hours):
        raise argparse.ArgumentTypeError("Enter a comma-separated list of local hours from 0 to 23.")
    return hours


def main() -> None:
    parser = argparse.ArgumentParser(description="Compare the Clarkston models on the same held-out weeks.")
    parser.add_argument("--folds", type=int, default=4, help="Number of weekly holdout windows.")
    parser.add_argument("--output", type=Path, default=Path("runs/comparisons"))
    parser.add_argument("--peak-hours", type=parse_peak_hours, default=(), help="Comma-separated local hour starts.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("demo", help="Compare on the generated sample.")
    real = commands.add_parser("run", help="Compare on approved normalized hourly data.")
    real.add_argument("--input", type=Path, required=True)
    real.add_argument("--holdout-end", type=date.fromisoformat, required=True, help="Exclusive local end date.")
    real.add_argument("--operating-hours", type=Path, help="Approved weekly hours and dated exceptions.")
    args = parser.parse_args()
    if args.folds < 1:
        parser.error("--folds must be at least 1.")

    synthetic = args.command == "demo"
    try:
        if synthetic:
            end = date(2026, 11, 2)
            hours = OperatingHours((DEMO_TRADING_HOURS,) * 7, {})
            with TemporaryDirectory() as temporary:
                path = Path(temporary) / "sample.csv"
                demo_data(end).to_csv(path, index=False)
                data, digest = read_history(path)
        else:
            end = args.holdout_end
            hours = OperatingHours.read(args.operating_hours) if args.operating_hours else None
            data, digest = read_history(args.input)

        rows, report = evaluate(data, end, args.folds, hours, args.peak_hours)
        path = save_comparison(args.output, rows, {
            "store_id": STORE,
            "timezone": TIMEZONE.key,
            "input_kind": "synthetic" if synthetic else "provided_csv",
            "input_sha256": digest,
            "holdout_end_date_exclusive": end.isoformat(),
            "baseline_model": "seasonal_average",
            "seasonal_window_weeks": BASELINE_WEEKS,
            "operating_hours_supplied": hours is not None,
            "backtest": report,
        })
    except (OSError, ValueError) as error:
        parser.exit(1, f"Model comparison failed: {error}\n")

    print(f"Three-model holdout comparison saved to {path}")


if __name__ == "__main__":
    main()
