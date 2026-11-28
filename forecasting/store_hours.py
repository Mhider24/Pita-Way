from dataclasses import dataclass
from datetime import date
import json
from pathlib import Path

import pandas as pd

WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")
Hours = tuple[int, int] | None


def parse_window(value: object) -> Hours:
    if value is None:
        return None
    if (
        not isinstance(value, list)
        or len(value) != 2
        or any(type(hour) is not int for hour in value)
        or not 0 <= value[0] < value[1] <= 24
    ):
        raise ValueError("Trading hours must be [first_hour, end_hour_exclusive] or null for a closure.")
    return value[0], value[1]


@dataclass(frozen=True)
class OperatingHours:
    weekly: tuple[Hours, ...]
    exceptions: dict[date, Hours]

    @classmethod
    def read(cls, path: Path) -> "OperatingHours":
        data = json.loads(path.read_text(encoding="utf-8-sig"))
        if not isinstance(data, dict) or set(data) - {"weekly", "exceptions"}:
            raise ValueError("Operating hours JSON uses 'weekly' and optional dated 'exceptions'.")
        weekly = data.get("weekly")
        if not isinstance(weekly, dict) or set(weekly) != set(WEEKDAYS):
            raise ValueError("Provide one verified trading window for each weekday from mon to sun.")
        exceptions = data.get("exceptions", {})
        if not isinstance(exceptions, dict):
            raise ValueError("Operating hours exceptions must map ISO dates to windows or closures.")
        return cls(
            tuple(parse_window(weekly[day]) for day in WEEKDAYS),
            {date.fromisoformat(day): parse_window(window) for day, window in exceptions.items()},
        )

    def closed_slots(self, local_hours: pd.DatetimeIndex) -> list[bool]:
        closed = []
        for hour in local_hours:
            window = self.exceptions.get(hour.date(), self.weekly[hour.weekday()])
            closed.append(window is None or not window[0] <= hour.hour < window[1])
        return closed
