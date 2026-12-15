"""Translate sample daily sales bands into hourly coverage using the team's role equation."""
import json
from math import ceil, floor
from pathlib import Path

from forecasting.staffing_targets import staffing_targets

SAMPLE_GUIDE = Path(__file__).resolve().parents[1] / "config" / "demo-labor.json"


def roles(sales: float, splh: float, rule: dict) -> tuple[int, int, int]:
    demand = ceil(sales / (splh * rule["planningFactor"]))
    staff = max(rule["minPerHour"], demand)
    leads = 2 if staff >= rule["twoLeadsFrom"] else 1
    # Match Math.round for nonnegative values and cover all three stations.
    prep = max(1, floor((staff - leads) * rule["prepShare"] + 0.5))
    return leads, max(1, staff - leads - prep), prep


def add_sample_staffing(days: list[dict], hours: list[dict]) -> dict:
    guide = json.loads(SAMPLE_GUIDE.read_text(encoding="utf-8"))
    targets = staffing_targets({"staffing_inputs": days}, guide, "synthetic")
    for day, target in zip(days, targets["days"], strict=True):
        day.update(target)
        if day["status"] != "sales_target_ready":
            continue
        rows = [h for h in hours if h["hour_start_local"][:10] == day["local_date"]]
        opened = [i for i, h in enumerate(rows) if h["prediction_status"] != "closed"]
        if any(h["baseline_sales_usd"] < 0 for h in rows):
            day.update(status="review_negative_sales", sales_based_labor_hours=None)
            continue
        total = 0
        for i, hour in enumerate(rows):
            if i in opened:
                counts = roles(hour["baseline_sales_usd"], day["sales_per_labor_hour"], guide["staffingEquation"])
                activity = "Service"
            elif opened and opened[0] - guide["prepHours"] <= i < opened[0]:
                counts, activity = (1, 0, 1), "Opening prep"
            elif opened and opened[-1] < i <= opened[-1] + guide["closeHours"]:
                counts, activity = (1, 1, 0), "Close-down"
            else:
                counts, activity = (0, 0, 0), "Closed"
            hour["staffing"] = dict(activity=activity, leads=counts[0], line=counts[1], prep=counts[2],
                                    headcount=sum(counts))
            total += sum(counts)
        day["recommended_labor_hours"] = total
    return guide
