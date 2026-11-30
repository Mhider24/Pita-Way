import argparse
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
import json
from pathlib import Path


def decimal_value(value: object, field: str) -> Decimal:
    try:
        number = Decimal(str(value))
    except InvalidOperation as error:
        raise ValueError(f"{field} must be numeric.") from error
    if not number.is_finite():
        raise ValueError(f"{field} must be finite.")
    return number


def read_bands(guide: dict) -> list[tuple[Decimal, Decimal]]:
    items = guide.get("bands")
    if not isinstance(items, list) or not items:
        raise ValueError("The guide needs at least one sales band.")
    bands = []
    for item in items:
        minimum = decimal_value(item["min_daily_sales_usd"], "Minimum daily sales")
        splh = decimal_value(item["sales_per_labor_hour"], "Sales per labor hour")
        if minimum < 0 or splh <= 0 or (bands and minimum <= bands[-1][0]):
            raise ValueError("Sales band minimums must increase from zero or higher and SPLH must be positive.")
        bands.append((minimum, splh))
    return bands


def target_for_day(day: dict, bands: list[tuple[Decimal, Decimal]]) -> dict:
    local_date = date.fromisoformat(day["local_date"])
    expected, estimated = day["expected_hours"], day["estimated_hours"]
    if (
        type(expected) is not int or type(estimated) is not int
        or expected <= 0 or not 0 <= estimated <= expected
    ):
        raise ValueError("Expected and estimated hours must be valid coverage counts.")

    result = {
        "local_date": local_date.isoformat(),
        "expected_hours": expected,
        "estimated_hours": estimated,
        "forecast_sales_usd": day["forecast_sales_usd"],
        "sales_per_labor_hour": None,
        "sales_based_labor_hours": None,
        "status": "incomplete_forecast",
    }
    if estimated < expected or day["forecast_sales_usd"] is None:
        return result

    sales = decimal_value(day["forecast_sales_usd"], "Forecast sales")
    if sales < 0:
        return {**result, "status": "review_negative_sales"}

    band = next(((minimum, splh) for minimum, splh in reversed(bands) if sales >= minimum), None)
    if band is None:
        return {**result, "status": "missing_sales_band"}

    minimum, splh = band
    hours = (sales / splh).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return {
        **result,
        "band_min_daily_sales_usd": float(minimum),
        "sales_per_labor_hour": float(splh),
        "sales_based_labor_hours": float(hours),
        "status": "sales_target_ready",
    }


def staffing_targets(snapshot: dict, guide: dict, sales_basis: str) -> dict:
    basis = guide.get("sales_basis")
    if not isinstance(basis, str) or not basis.strip() or basis != sales_basis:
        raise ValueError("The forecast sales basis must match the Labor guide's sales basis.")
    source = guide.get("source")
    if not isinstance(source, str) or not source.strip():
        raise ValueError("Enter the source or version of the Labor guide.")
    bands = read_bands(guide)
    days = snapshot.get("staffing_inputs")
    if not isinstance(days, list) or not days:
        raise ValueError("Use a forecast snapshot containing daily staffing inputs.")
    return {
        "guide_source": source,
        "sales_basis": basis,
        "days": [target_for_day(day, bands) for day in days],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Calculate sales-based labor hours from a forecast snapshot.")
    parser.add_argument("--snapshot", type=Path, required=True, help="Saved /api/forecast/latest JSON.")
    parser.add_argument("--guide", type=Path, required=True, help="Guide sales bands and SPLH values as JSON.")
    parser.add_argument("--sales-basis", required=True, help="Sales definition used by the forecast.")
    args = parser.parse_args()
    try:
        snapshot = json.loads(args.snapshot.read_text(encoding="utf-8-sig"))
        guide = json.loads(args.guide.read_text(encoding="utf-8-sig"))
        if not isinstance(snapshot, dict) or not isinstance(guide, dict):
            raise ValueError("The snapshot and guide must be JSON objects.")
        report = staffing_targets(snapshot, guide, args.sales_basis)
        print(json.dumps(report, indent=2, allow_nan=False))
    except (OSError, ValueError, KeyError, TypeError, InvalidOperation) as error:
        parser.exit(1, f"Staffing target calculation failed: {error}\n")


if __name__ == "__main__":
    main()
