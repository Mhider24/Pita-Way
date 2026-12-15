"""Run the classroom replay and the two normal entry points on loopback."""
import argparse
from contextlib import contextmanager
from http.cookiejar import CookieJar
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import subprocess
import sys
import time
from urllib.error import HTTPError, URLError
from urllib.request import build_opener, HTTPCookieProcessor, Request

ROOT = Path(__file__).resolve().parent
URL = "http://127.0.0.1:3000"
API_URL = "http://127.0.0.1:8000"
PYTHON = sys.executable


def wait_for(process, url):
    for _ in range(100):
        if process.poll() is not None:
            raise RuntimeError("Service exited during startup. Read the terminal output above.")
        try:
            with build_opener().open(url + "/api/auth/mode", timeout=2) as result:
                if json.load(result)["demo"] is True:
                    return
        except (OSError, URLError, ValueError):
            time.sleep(0.25)
    raise RuntimeError("Could not reach the demo service at " + url)


def stop(process):
    if process.poll() is not None:
        return
    if os.name == "nt":
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)
    else:
        os.killpg(process.pid, signal.SIGTERM)
    try:
        process.wait(timeout=4)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait()


def service(args, env):
    return subprocess.Popen(args, cwd=ROOT, env=env, start_new_session=os.name != "nt")


@contextmanager
def servers():
    env = {k: v for k, v in os.environ.items() if not k.startswith(("PITA_", "VITE_"))
           and k not in {"DATABASE_URL", "DEMO_PASSWORD", "AUTH_ALLOW_PASSWORDLESS", "SESSION_HOURS"}}
    env["PITA_MODE"] = "demo"
    npm = shutil.which("npm.cmd" if os.name == "nt" else "npm")
    if not npm or not (ROOT / "node_modules" / "vite").is_dir():
        raise RuntimeError("Install Node.js, then run npm ci from the project folder.")
    for port in (8000, 3000):
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                raise RuntimeError(f"Port {port} is in use. Stop the previous server and try again.")
    subprocess.run([PYTHON, "forecasting/sync.py", "--source", "demo", "--as-of", "2026-12-15"],
                   check=True, cwd=ROOT, env=env)
    api = service([PYTHON, "-m", "uvicorn", "forecasting.api:app", "--host", "127.0.0.1", "--port", "8000"], env)
    try:
        wait_for(api, API_URL)
        web = service([npm, "run", "dev"], env)
        try:
            wait_for(web, URL)
            print(f"Ready. Open {URL} and click Open Clarkston demo. Press Ctrl+C to stop.", flush=True)
            yield api, web
        finally:
            stop(web)
    finally:
        stop(api)


def smoke_check():
    """Use a new session and verify a real login and both weeks through Vite."""
    http = build_opener(HTTPCookieProcessor(CookieJar()))
    endpoint = URL + "/api/forecast/latest?store=clarkston"
    try:
        http.open(endpoint, timeout=5)
    except HTTPError as exc:
        assert exc.code == 401
    else:
        raise RuntimeError("Anonymous forecast access was allowed.")
    # The development server must never serve the local session database or run files.
    sample_run = max(item for item in (ROOT / "runs").iterdir() if (item / "metrics.json").is_file())
    for path in ["/data/class-demo.db", "/runs/" + sample_run.name + "/metrics.json"]:
        try:
            with http.open(URL + path, timeout=5):
                raise RuntimeError("Unexpected access to local data through the frontend.")
        except HTTPError as exc:
            assert exc.code in {403, 404}
    seed = json.loads((ROOT / "src/data/org-seed.json").read_text(encoding="utf-8"))
    email = next(u["signInReference"] for u in seed["users"] if u["id"] == "u-dm")
    request = Request(URL + "/api/auth/sign-in", data=json.dumps({"email": email}).encode(),
                      headers={"Content-Type": "application/json", "X-Requested-With": "pita-way"})
    with http.open(request, timeout=5) as result:
        assert json.load(result)["user"]["role"] == "district_manager"
    for week in ["2026-12-07", "2026-12-14"]:
        with http.open(endpoint + "&week=" + week, timeout=10) as result:
            data = json.load(result)
        run = data["run"]
        assert run["input_kind"] == "synthetic" and run["forecast_start_date"] == week
        assert run["store_id"] == "clarkston" and run["seasonal_window_weeks"] == 8
        assert len(data["hours"]) == 168 and len(data["staffing_inputs"]) == 7
        assert all(d["status"] == "sales_target_ready" for d in data["staffing_inputs"])
        print("Verified", week, run["run_id"], data["staffing_inputs"][0])
    http.open(Request(URL + "/api/auth/sign-out", data=b"", headers={"X-Requested-With": "pita-way"}), timeout=5).close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true", help="Check both weeks through Vite, then stop.")
    args = parser.parse_args()
    try:
        with servers() as processes:
            if args.check:
                smoke_check()
            else:
                while all(p.poll() is None for p in processes):
                    time.sleep(1)
                raise RuntimeError("A service stopped. Check the terminal output above.")
    except KeyboardInterrupt:
        print("Stopped both services.")
    except (OSError, RuntimeError, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error))


if __name__ == "__main__":
    main()
