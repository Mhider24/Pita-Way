# Pita Way | Hourly demand and crew coverage

**[Install and run the prototype](HOW_TO_RUN.md)**

This local senior design prototype forecasts Clarkston sales and order counts, then recommends hourly crew coverage under a clearly labeled example labor guide. It includes an independent synthetic classroom replay. Keep both services on loopback. The prototype has no production identity provider or production deployment configuration.

## From sales to staffing

| Step | File | What happens |
| --- | --- | --- |
| Start | `start_demo.py` | Resets the child processes to demo mode, regenerates two weeks, then starts Uvicorn and Vite. |
| Read | `forecasting/sync.py` | Fills an in-memory SQLite table shaped like Toast hourly sales. Runs the same parameterized, read-only query used for an optional Azure refresh. |
| Validate | `forecasting/prepare_toast.py`, `hourly_data.py`, `store_hours.py`, `report_coverage.py` | Checks store, row count, local date and hour, duplicate keys, numeric fields and the calendar. Converts Detroit timestamps to UTC. Preserves missing hours and explicit zeros separately. |
| Predict | `forecasting/run.py`, `model.py` | Uses up to eight previous matching weekdays and local hours. Only earlier observations contribute. Calculates four historical validation weeks. Joins any later actuals by UTC hour only after prediction. |
| Publish | `forecasting/api.py` | Selects the newest completed seasonal snapshot for a requested week. Checks every timestamp and store, returns hourly values and daily totals and flags older data. |
| Staff | `forecasting/staffing_targets.py`, `recommend.py`, `config/demo-labor.json` | Computes the sales-based labor target and hourly role coverage. Withholds staffing for an incomplete day. Private forecasts have no example rules applied. |
| Display | `src/data/forecast-api.ts`, `src/views/clarkston-preview.tsx`, `src/components/coverage-table.tsx` | Fetches the data through the Vite proxy, shows matching dates, charts, held-out actuals and the coverage table. |
| Authorize | `backend/auth.py`, `db.py`, `access.py`, `messaging.py` | Checks sessions and enterprise membership. The forecast also requires an assigned Clarkston district or store manager. The messaging system checks conversations separately. |

The first sample query covers September 14 through December 14, 2026, inclusive. It produces 1,012 synthetic open-hour observations and 2,209 local time slots with verified closed hours, including the extra fall-back hour. Both weekly snapshots use the same input. They have different cutoffs. December 14 actuals are held back for display. Data through Sunday, December 13 supply the December 14 forecast. The demo creates snapshots in `runs/` and a fictional organization from `src/data/org-seed.json` in `data/class-demo.db`. Repeating it writes a new snapshot without appending rows to a sales database.

## Explain the Monday example

The December 14 daily forecast is **$3,200.56** in sales and **220.75** expected orders. The UI rounds order totals to one decimal place. The example uses $72 in sales per labor hour below $4,000 daily sales and $82 at or above $4,000. Divide $3,200.56 by $72 to get **44.45 labor hours**.

For each open hour, divide forecast sales by the day's rate times 1.3 and round up. The sample equation sets a minimum of two and requires at least one person at each of three stations. At eight or more planned people it allocates a second lead. Prep gets 30% of the remaining positions, rounded to the nearest person with a minimum of one. Line cooks cover the rest with a minimum of one. At noon, $450.55 divided by $93.60 rounds up to **five**. A lead and prep cook cover 9 AM opening prep. A lead and line cook cover the 9 PM close. The per-hour counts total **45 labor hours** for Monday.

These example values illustrate the calculation. Operations still needs to confirm the sales definition, exact bands, opening and closing rules and minimum crew. The connected view recommends counts by role. Employee assignment, breaks, compliance checks and publishable schedules remain outside this calculation. XGBoost and the tree baseline remain optional experiments. The API deliberately serves the seasonal pilot.

## Separate entry points

After the installation steps in the guide, run these commands from the project root. On Windows substitute `.\.venv\Scripts\python.exe` for `.venv/bin/python` and `npm.cmd` for `npm`. Use the same host for the browser and both servers. Set no environment variables for the demo.

**Terminal 1**

```sh
.venv/bin/python forecasting/sync.py --source demo --as-of 2026-12-15
.venv/bin/python -m uvicorn forecasting.api:app --host 127.0.0.1 --port 8000
```

**Terminal 2**

```sh
npm run dev
```

Open [the app](http://127.0.0.1:3000) and sign in. The browser sends its session cookie, active enterprise and expected account to `GET /api/forecast/latest?store=clarkston&week=2026-12-14`. Omitting the week selects the most recent available week. The payload includes the run ID, UTC generation time, last observed hour, hourly predictions, matched actuals, backtest summary and daily staffing. Before sign-in, the endpoint returns HTTP 401. An unassigned role gets 403. A missing week gets 404. The server withholds an inconsistent snapshot.

**Refresh** re-reads the selected week. **Latest week** clears an older selection. Regenerate the snapshots by rerunning the first command or restarting the launcher. There is no background sync in this application. The UI flags a finished week, a snapshot older than 48 hours and missing or old source timestamps. Date and age checks happen when a snapshot is requested.

## Verification

Stop existing services first. The same commands run the application checks used by the integration workflow.

```sh
.venv/bin/python -m pip install -r forecasting/requirements-dev.txt
.venv/bin/python -m pytest -q tests
npm run build
.venv/bin/python start_demo.py --check
```

The optional Chromium check selects a store and week, checks the rendered table against network responses, tests the sample gap and stops its own API to verify the unavailable state. The deliberate shutdown causes an expected proxy connection error. It is separate from the class install.

```sh
.venv/bin/python -m pip install playwright==1.62.0
.venv/bin/python -m playwright install chromium
.venv/bin/python -m checks.browser_demo
```

For authorized source work, see [the separate private run instructions](PRIVATE_RUN.md). Keep private credentials, exports, run directories, message databases and logs outside any submitted archive.
