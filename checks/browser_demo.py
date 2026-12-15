"""Optional integration test. Run python -m checks.browser_demo in the project venv."""
import json
import math
import os
from playwright.sync_api import sync_playwright, expect
from start_demo import servers, stop, URL


def exercise(page):
    page.set_default_timeout(12000)
    errors = []
    page.on("pageerror", lambda error: errors.append(str(error)))
    page.goto(URL)
    page.get_by_role("button", name="Open Clarkston demo").click()
    expect(page.get_by_text("Synthetic data · API")).to_be_visible()
    location = page.get_by_label("Location", exact=True)
    location.click()
    page.get_by_role("option", name="Birmingham #104").click()
    expect(page.get_by_text("Sample workspace", exact=False)).to_be_visible()
    location.click()
    page.get_by_role("option", name="Clarkston #101").click()
    week = page.get_by_label("Forecast week", exact=True)
    expect(week).to_have_value("2026-12-14")
    for selected in ["2026-12-07", "2026-12-14"]:
        with page.expect_response(lambda r: "/api/forecast/latest?" in r.url and "week=" + selected in r.url) as received:
            week.select_option(selected)
        response = received.value
        assert response.ok
        snapshot = response.json()
        assert snapshot["run"]["forecast_start_date"] == selected
        assert snapshot["run"]["input_kind"] == "synthetic"
        assert len(snapshot["hours"]) == 168
        expect(week).to_have_value(selected)
        if selected == "2026-12-07":
            expect(page.get_by_text("Stale or historical data", exact=False)).to_be_visible()
        noon = snapshot["hours"][12]
        day = snapshot["staffing_inputs"][0]
        expect(page.get_by_text('${:,.2f}'.format(day["forecast_sales_usd"]), exact=True)).to_be_visible()
        row = page.get_by_role("row").filter(has_text="12:00 PM")
        expect(row).to_contain_text('${:,.2f}'.format(noon["baseline_sales_usd"]))
        expect(row).to_contain_text('${:,.2f}'.format(noon["actual_sales_usd"]))
        assert len(noon["comparable_dates"]) == 8
        print(json.dumps(dict(url=response.url, code=response.status, run=snapshot["run"], day=day, noon=noon)))
    page.get_by_role("tab", name="Orders").click()
    expect(page.get_by_role("region", name="Hourly forecast and actual orders chart")).to_be_visible()
    page.get_by_label("Forecast date", exact=True).select_option("2026-12-15")
    expect(page.get_by_text("No actual orders", exact=False)).to_be_visible()
    page.get_by_label("Forecast date", exact=True).select_option("2026-12-14")
    with page.expect_response(lambda r: "/api/forecast/latest?" in r.url and "week=2026-12-14" in r.url) as received:
        page.get_by_role("button", name="Schedule", exact=True).click()
    assert received.value.json()["run"]["run_id"] == snapshot["run"]["run_id"]
    expect(page.get_by_text("Recommended crew by hour")).to_be_visible()
    crew = noon["staffing"]
    expected = math.ceil(noon["baseline_sales_usd"] / (day["sales_per_labor_hour"] * 1.3))
    assert expected == crew["headcount"] == crew["leads"] + crew["prep"] + crew["line"]
    assert day["recommended_labor_hours"] == sum(h["staffing"]["headcount"] for h in snapshot["hours"][:24])
    cells = page.get_by_role("row").filter(has_text="12:00 PM").get_by_role("cell").all_inner_texts()
    assert cells[-4:] == [str(crew[k]) for k in ["leads", "line", "prep", "headcount"]], cells
    print("Rendered crew", cells)
    page.get_by_label("Data source").select_option("missing-hour")
    expect(page.get_by_text("Static sample · Browser only")).to_be_visible()
    expect(page.get_by_text("No actual sales recorded", exact=False)).to_be_visible()
    page.get_by_label("Data source").select_option("live")
    expect(page.get_by_text("Recommended crew by hour")).to_be_visible()
    assert not errors, errors


def main():
    with servers() as (api, _), sync_playwright() as pw:
        browser = pw.chromium.launch(executable_path=os.environ.get("TEST_CHROMIUM") or None)
        page = browser.new_page(viewport={"width": 1440, "height": 960})
        try:
            exercise(page)
            stop(api)
            page.get_by_role("button", name="Refresh", exact=True).click()
            expect(page.get_by_text("Forecast API unavailable", exact=False)).to_be_visible()
            expect(page.get_by_text("Recommended crew by hour")).to_have_count(0)
            print("PASS: live proxy, rendered forecast, scheduling, historical, static gap and unavailable states")
        finally:
            browser.close()


if __name__ == "__main__":
    main()
