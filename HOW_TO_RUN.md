# Pita Way | Run the Clarkston class demo

**Start here.** The prototype turns hourly sales history into a seven-day demand forecast and a suggested crew by hour. It generates its own synthetic data. No Azure account, Toast credentials, environment file, database installation or password is needed.

## 1. Install once

Use **64-bit Python 3.12**, **Node.js 24 with npm 11** and a current Chrome or Edge browser. Initial setup downloads dependencies from PyPI and npm. Extract the entire ZIP into a writable local folder. Open a terminal in the folder containing this guide, `start_demo.py` and `package.json`. Keep ports 3000 and 8000 free.

### Windows PowerShell

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r forecasting/requirements-local.txt
npm.cmd ci
.\.venv\Scripts\python.exe start_demo.py
```

### macOS or Linux

```sh
python3.12 -m venv .venv
.venv/bin/python -m pip install -r forecasting/requirements-local.txt
npm ci
.venv/bin/python start_demo.py
```

Wait for **Ready** in the terminal. Leave it open and visit [http://127.0.0.1:3000](http://127.0.0.1:3000). For later runs, repeat only the last command. Press **Ctrl+C** in the terminal to stop both services.

## 2. Reproduce the demo

1. Click **Open Clarkston demo**. This signs in as a fictional district manager. If an existing session opens, choose **Sales forecast** and **Clarkston #101** in the top-right location menu.
2. Keep **Data source** on **Forecast API**. Confirm the **Synthetic data · API** badge. The two static samples bypass the model and are only for demonstrating missing values.
3. Select **Forecast week → 2026-12-07**, then choose **2026-12-14**. Keep **Forecast date** on **2026-12-14**. The dates are fixed so everyone sees the same result. A historical-data warning is expected when replaying an old week.
4. Compare **Sales $** with **Orders** and scroll to **12:00 PM EST**. The row shows a **$450.55** forecast, **$475.89** in held-out sample sales, **30.5** expected orders and **34** sample orders. Eight earlier Mondays supplied the forecast. Select **Include closed hours** to inspect all 24 rows.
5. Open **Schedule**. The selected week and day carry over. Noon needs **five people** under the sample rules. Look for **one shift lead, three line cooks and one prep cook**. The daily sales target is **44.45 labor hours**. Hourly role coverage, prep and closing produce **45 recommended hours**.
6. Optional — choose **Static sample · Gap** to see a missing actual. Switch back to **Forecast API** for the computed results. Use **Refresh** to read an already generated snapshot.

The first week has a full set of synthetic trading-hour actuals. For the second week, only Monday has actuals. The model cannot see them until after it produces that week's estimates. Other locations and the dashboard have separate simulated records. Only the Clarkston manager views demonstrate this Python forecast and staffing calculation.

## 3. Check or troubleshoot

| Symptom | What to do |
| --- | --- |
| Port already in use | Stop the old demo with Ctrl+C. Restart the launcher. |
| Missing module or command | Check the Python and Node versions, then rerun the three install commands in the extracted project folder. Use the virtual environment's Python for startup. |
| API unavailable | Keep the terminal running. Check that both services started. Reopen the browser URL above and retry. |
| Historical data | The replay deliberately stops at December 14, 2026. A new run updates the generation timestamp while retaining the same data. |
| Wrong role or a static sample | Open the root URL in a private window and choose **Open Clarkston demo**. |
| First visit is slow | Wait for Vite to finish preparing the frontend. The first run also creates a local SQLite database. |

For an automated check, stop the demo and append `--check` to the last command. The check starts both servers, confirms anonymous requests fail, checks local files are blocked, signs in, reads both weeks through Vite and stops. A 401 before sign-in and denied file requests in this check are expected. The [technical overview](README.md) includes separate startup commands and test instructions.
