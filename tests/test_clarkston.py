"""Exercise the source adapter through to the authenticated forecast response with local data."""
import csv
from datetime import date, datetime, timezone
import json
import math
from pathlib import Path
import secrets
import shutil
import sys

from fastapi.testclient import TestClient
import pandas as pd
import pytest

from backend import db
from backend.setup_manager import provision
from forecasting.api import app, daily_staffing_inputs, freshness, read_hours
from forecasting.recommend import add_sample_staffing
from forecasting.staffing_targets import staffing_targets

# These modules are also used as command-line scripts in the original project.
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "forecasting"))
from hourly_data import TIMEZONE, read_history, week_hours
from prepare_toast import prepare
from sync import HEADER, fetch, sample_connection, sync

END = date(2026, 12, 15)
URL = "/api/forecast/latest"
HEADERS = {"X-Requested-With": "pita-way"}
USERS = {u["id"]: u["signInReference"] for u in json.loads(
    (db.ROOT / "src/data/org-seed.json").read_text(encoding="utf-8"))["users"]}


@pytest.fixture(scope="module")
def replay(tmp_path_factory):
    output = tmp_path_factory.mktemp("runs")
    runs = sync(END, output, demo=True)
    assert len(runs) == 2
    assert not any(d.name.startswith(".source-") for d in output.iterdir())
    return runs


@pytest.fixture
def client(tmp_path, monkeypatch, replay):
    monkeypatch.setenv("PITA_MODE", "demo")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setenv("PITA_RUNS_DIR", str(replay[0].parent))
    monkeypatch.setattr(db, "DEMO_DB", tmp_path / "demo.db")
    engine = db.make_engine()
    monkeypatch.setattr(db, "_engine", engine)
    with TestClient(app) as test_client:
        test_client.headers.update(HEADERS)
        yield test_client
    engine.dispose()


def login(client, uid):
    assert client.post("/api/auth/sign-in", json={"email": USERS[uid]}).status_code == 200


def test_access_is_per_manager_store_and_enterprise(client):
    assert client.get(URL).status_code == 401
    for uid in ("u-crew-101", "u-sl-101", "u-sm-104", "u-hg-dm", "u-admin"):
        login(client, uid)
        assert client.get(URL).status_code == 403
    login(client, "u-sm-101")
    assert client.get(URL, headers={"X-Enterprise": "hg"}).status_code == 403
    assert client.get(URL, headers={"X-Session-User": "u-dm"}).status_code == 409
    assert client.get(URL, params={"store": "troy"}).status_code == 404
    assert client.get(URL, params={"week": "2026-01-01"}).status_code == 404
    assert client.get(URL, params={"week": "unavailable"}).status_code == 422
    assert client.get(URL).status_code == 200
    client.post("/api/auth/sign-out")
    assert client.get(URL).status_code == 401


def test_seasonal_forecast_is_reproducible_without_leakage(client, replay):
    login(client, "u-dm")
    result = client.get(URL)
    assert result.headers["cache-control"] == "no-store"
    data = result.json()
    assert data["available_weeks"] == ["2026-12-14", "2026-12-07"]
    assert client.get(URL + "?week=2026-12-07").json()["run"]["run_id"] == replay[0].name
    run = data["run"]
    assert run["run_id"] == replay[1].name
    assert run["ingestion"]["source_rows"] == 1012 and run["ingestion"]["unresolved_hours"] == 0
    assert run["training_usable_hours"] == 2185 and run["observed_training_hours"] == 1001
    assert run["last_training_observation"] == "2026-12-13T20:00:00-05:00"
    assert run["ingestion"]["latest_observation"] == "2026-12-14T20:00:00-05:00"
    history, _ = read_history(replay[1] / "synthetic_input.csv")
    local = history.tz_convert(TIMEZONE)
    for h in data["hours"]:
        if h["prediction_status"] == "closed":
            assert h["baseline_sales_usd"] == 0
            continue
        hour = pd.Timestamp(h["hour_start_local"]).tz_convert(TIMEZONE)
        previous = [hour - pd.DateOffset(weeks=n) for n in range(1, 9)]
        assert max(previous).date() < date(2026, 12, 14)
        assert h["comparable_dates"] == [p.date().isoformat() for p in previous]
        for field in ("sales_usd", "order_count"):
            assert h["baseline_" + field] == pytest.approx(local.loc[previous, field].mean())
            assert h["actual_" + field] == (local.loc[hour, field] if hour.date() < END else None)


def test_daily_rule_and_all_hourly_role_counts(client):
    login(client, "u-dm")
    data = client.get(URL).json()
    assert len(data["staffing_inputs"]) == 7
    for day in data["staffing_inputs"]:
        rows = [row for row in data["hours"] if row["hour_start_local"].startswith(day["local_date"])]
        assert len(rows) == 24
        sales = round(sum(h["baseline_sales_usd"] for h in rows), 2)
        assert sales == day["forecast_sales_usd"]
        splh = 72 if sales < 4000 else 82
        assert day["sales_per_labor_hour"] == splh
        assert abs(day["sales_based_labor_hours"] - sales / splh) <= .005001
        total = 0
        for i, h in enumerate(rows):
            crew = h["staffing"]
            if 10 <= i < 21:
                target = max(2, math.ceil(h["baseline_sales_usd"] / (splh * 1.3)))
                lead = 2 if target >= 8 else 1
                prep = max(1, math.floor((target - lead) * .3 + .5))
                expected = (lead, max(1, target - lead - prep), prep)
            else:
                expected = {9: (1, 0, 1), 21: (1, 1, 0)}.get(i, (0, 0, 0))
            assert tuple(crew[k] for k in ("leads", "line", "prep")) == expected
            assert sum(expected) == crew["headcount"]
            total += sum(expected)
        assert day["recommended_labor_hours"] == total


def test_incomplete_input_does_not_create_staffing():
    rows = [dict(hour_start_local="2026-12-14T11:00:00-05:00", baseline_sales_usd=None,
                 baseline_order_count=None, prediction_status="no_comparable_history")]
    days = daily_staffing_inputs(rows)
    guide = add_sample_staffing(days, rows)
    assert days[0]["status"] == "incomplete_forecast" and days[0]["sales_based_labor_hours"] is None
    assert "staffing" not in rows[0]
    with pytest.raises(ValueError, match="basis"):
        staffing_targets({"staffing_inputs": days}, guide, "other")


def test_wrong_store_and_duplicate_rejected(tmp_path):
    path = tmp_path / "export.csv"
    row = ["clarkston", "2026-12-14", 12, 100, 6, 2]
    for rows, reason in [([row, row], "Duplicate"), ([["other", *row[1:]], row], "Clarkston"), ([row], "incomplete")]:
        with path.open("w", newline="") as f:
            csv.writer(f).writerows([HEADER, *rows])
        with pytest.raises(ValueError, match=reason):
            prepare([path], set())


@pytest.mark.parametrize(("day", "ambiguous", "size"), [("2026-03-08", 2, 23), ("2026-11-01", 1, 25)])
def test_dst_unknown_hours_and_confirmed_zeros(tmp_path, day, ambiguous, size):
    path = tmp_path / "sample.csv"
    with path.open("w", newline="") as f:
        csv.writer(f).writerows([HEADER, ["clarkston", day, ambiguous, 77, 2, 3],
                                ["clarkston", day, 12, 0, 0, 3], ["clarkston", day, 13, "", 3, 3]])
    frame, stats = prepare([path], set())
    assert stats["skipped_dst_rows"] == 1
    assert stats["hours_by_status"] == {"missing": size - 2, "confirmed_zero": 1, "invalid": 1}
    assert len(frame) == size and frame.hour_start.is_unique
    assert len(week_hours(date.fromisoformat(day))) == 6 * 24 + size


def test_parameterized_bounded_read_and_retries():
    calls, waits = [], []
    def flaky():
        calls.append(1)
        if len(calls) < 3:
            raise OSError("08S01", "transient")
        return sample_connection(END)
    rows = fetch(flaky, date(2026, 12, 13), END, waits.append)
    assert len(rows) == 22 and waits == [1, 2]
    assert {r[1] for r in rows} == {"2026-12-13", "2026-12-14"}
    assert rows == fetch(lambda: sample_connection(END), date(2026, 12, 13), END)
    with pytest.raises(ValueError, match="92"):
        fetch(flaky, date(2026, 1, 1), END)
    def unauthorized():
        raise OSError("28000", "must-never-leak")
    with pytest.raises(ValueError, match="28000") as error:
        fetch(unauthorized, date(2026, 12, 14), END, waits.append)
    assert "must-never-leak" not in str(error.value) and waits == [1, 2]


def test_no_publish_on_stale_source(tmp_path):
    with pytest.raises(ValueError, match="Stale source"):
        sync(END, tmp_path, demo=True, connect=lambda: sample_connection(date(2026, 12, 13)))
    assert not list(tmp_path.iterdir())


def test_corrupt_snapshots_fail_closed(tmp_path, replay):
    file = tmp_path / "forecast.csv"
    shutil.copy(replay[-1] / "forecast.csv", file)
    run = json.loads((replay[-1] / "metrics.json").read_text())
    content = file.read_text().splitlines()
    for row in (content[2], content[1].replace("clarkston", "other")):
        file.write_text("\n".join([content[0], row, *content[2:]]))
        with pytest.raises(ValueError, match="mismatched"):
            read_hours(tmp_path, run)
    assert len(freshness(run, datetime(2099, 1, 1, tzinfo=timezone.utc))) == 3


def test_private_local_identity_has_no_demo_access_or_guide(tmp_path, monkeypatch, replay):
    # Reclassify a local fixture in a temporary folder solely to exercise the private-mode boundary.
    monkeypatch.setenv("PITA_MODE", "private")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.setattr(db, "PRIVATE_ROOT", tmp_path)
    monkeypatch.setattr(db, "_engine", None)
    runs = tmp_path / "snapshots"
    monkeypatch.setenv("PITA_RUNS_DIR", str(runs))
    path = runs / replay[1].name
    shutil.copytree(replay[1], path)
    password = secrets.token_urlsafe(24)
    user = "manager@local.invalid"
    provision(user, password)
    with TestClient(app) as private:
        private.headers.update(HEADERS)
        assert private.get("/api/auth/mode").json() == {"demo": False}
        assert private.post("/api/auth/sign-in", json={"email": USERS["u-dm"]}).status_code == 401
        assert private.post("/api/auth/sign-in", json={"email": user, "password": password}).status_code == 200
        assert private.get(URL).status_code == 404
        metadata = json.loads((path / "metrics.json").read_text())
        metadata.update(input_kind="provided_csv", ingestion=None)
        (path / "metrics.json").write_text(json.dumps(metadata))
        data = private.get(URL).json()
        assert data["staffing_guide"] is None
        assert data["staffing_inputs"][0]["status"] == "awaiting_labor_guide"
        assert "staffing" not in data["hours"][12]
    db.get_engine().dispose()


def test_demo_refuses_external_database(monkeypatch):
    monkeypatch.setenv("PITA_MODE", "demo")
    monkeypatch.setenv("DATABASE_URL", "sqlite:///:memory:")
    with pytest.raises(RuntimeError, match="Unset DATABASE_URL"):
        db.database_url()
