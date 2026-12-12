"""Create the schema and load the organization seed (src/data/org-seed.json).

Run once against a new database:  python -m backend.seed
Seeding only happens when the enterprises table is empty, so it never overwrites real data.
"""
import json
import os
import re

from sqlalchemy import func, insert, select
from sqlalchemy.engine import Engine

from backend import db
from backend.passwords import hash_password

SEED_PATH = db.ROOT / "src" / "data" / "org-seed.json"
# Demo accounts share one password. Set DEMO_PASSWORD before seeding any shared database.
DEFAULT_DEMO_PASSWORD = "PitaWay-demo-2026"


def _crew_role(station: str) -> str:
    return "shift_lead" if station == "Shift Lead" else "crew_member"


def _slug(name: str) -> str:
    return re.sub(r"[^a-z0-9]+", ".", name.lower()).strip(".")


def build_accounts(seed: dict) -> list[dict]:
    """Named accounts from the seed, plus a sign-in account for every employee who doesn't have one."""
    location_enterprise = {loc["id"]: loc["enterpriseId"] for loc in seed["locations"]}
    domain = {e["id"]: e["emailDomain"] for e in seed["enterprises"]}
    stores = {loc["id"]: loc["storeNumber"] for loc in seed["locations"]}
    accounts = [dict(u) for u in seed["users"]]
    linked = {u.get("employeeId") for u in accounts}
    emails = {u["signInReference"].lower() for u in accounts}

    places: dict[str, list[str]] = {}
    for a in seed["assignments"]:
        places.setdefault(a["employeeId"], []).append(a["locationId"])

    for employee in seed["employees"]:
        if employee["id"] in linked:
            continue
        locs = places.get(employee["id"], [])
        if not locs:
            continue
        enterprise = location_enterprise[locs[0]]
        email = f"{_slug(employee['name'])}@{domain[enterprise]}"
        if email.lower() in emails:
            email = f"{_slug(employee['name'])}.{stores[locs[0]]}@{domain[enterprise]}"
        if email.lower() in emails:
            email = f"{_slug(employee['name'])}.{_slug(employee['id'])}@{domain[enterprise]}"
        emails.add(email.lower())
        accounts.append({
            "id": f"u-{employee['id']}",
            "name": employee["name"],
            "signInReference": email,
            "role": _crew_role(employee["station"]),
            "active": True,
            "employeeId": employee["id"],
            "enterpriseIds": sorted({location_enterprise[l] for l in locs}),
            "locationIds": locs,
        })
    return accounts


def seed_database(engine: Engine, demo_password: str | None = None) -> bool:
    """Create missing tables; load the seed into an empty database. Returns True when it seeded."""
    db.metadata.create_all(engine)
    with engine.begin() as conn:
        if conn.execute(select(func.count()).select_from(db.enterprises)).scalar_one():
            return False
        seed = json.loads(SEED_PATH.read_text(encoding="utf-8"))
        password_hash = hash_password(demo_password or os.environ.get("DEMO_PASSWORD") or DEFAULT_DEMO_PASSWORD)
        conn.execute(insert(db.enterprises), [{"id": e["id"], "name": e["name"]} for e in seed["enterprises"]])
        conn.execute(insert(db.locations), [
            {"id": l["id"], "enterprise_id": l["enterpriseId"], "name": l["name"],
             "store_number": l["storeNumber"], "district": l["district"]}
            for l in seed["locations"]
        ])
        accounts = build_accounts(seed)
        conn.execute(insert(db.users), [
            {"id": a["id"], "enterprise_id": a["enterpriseIds"][0], "name": a["name"], "email": a["signInReference"],
             "role": a["role"], "active": a["active"], "employee_id": a.get("employeeId"), "password_hash": password_hash}
            for a in accounts
        ])
        conn.execute(insert(db.user_enterprises), [
            {"user_id": a["id"], "enterprise_id": e} for a in accounts for e in a["enterpriseIds"]
        ])
        conn.execute(insert(db.user_locations), [
            {"user_id": a["id"], "location_id": l} for a in accounts for l in a["locationIds"]
        ])
    return True


if __name__ == "__main__":
    engine = db.get_engine()
    print("Seeded the database." if seed_database(engine) else "Database already has data; nothing seeded.")
