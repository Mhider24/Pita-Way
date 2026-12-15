"""Who may contact whom, derived from stored roles and store assignments.

Reporting lines follow the store assignments in `user_locations`: a store's manager is the store
manager assigned to it, and a district manager is responsible for exactly the stores assigned to them.
All rules are evaluated inside one enterprise; accounts outside it are never candidates.

| Role              | May start conversations with                                                  |
|-------------------|--------------------------------------------------------------------------------|
| crew / shift lead | crew, shift leads and store managers who share one of their stores             |
| store manager     | anyone sharing one of their stores, and other store managers in the enterprise |
| district manager  | anyone at their assigned stores, other district managers, administrators       |
| admin             | anyone in the enterprise                                                       |

Members of an existing conversation can always reply in it, so crew can answer a district manager
who wrote to them first.
"""
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.engine import Connection

from backend import db

STAFF_ROLES = {"crew_member", "shift_lead"}
GROUP_CREATORS = {"store_manager", "district_manager", "admin"}
MANAGER_ROLES = {"store_manager", "district_manager"}


@dataclass(frozen=True)
class Person:
    id: str
    name: str
    role: str
    location_ids: frozenset[str]


def enterprise_people(conn: Connection, enterprise_id: str) -> dict[str, Person]:
    """Active accounts assigned to the enterprise, with their stores in that enterprise."""
    members = conn.execute(
        select(db.users.c.id, db.users.c.name, db.users.c.role)
        .join(db.user_enterprises, db.user_enterprises.c.user_id == db.users.c.id)
        # `== True` renders as `= 1` on SQL Server, where `IS 1` would be invalid.
        .where(db.user_enterprises.c.enterprise_id == enterprise_id, db.users.c.active == True)  # noqa: E712
    ).all()
    stores: dict[str, set[str]] = {}
    for user_id, location_id in conn.execute(
        select(db.user_locations.c.user_id, db.user_locations.c.location_id)
        .join(db.locations, db.locations.c.id == db.user_locations.c.location_id)
        .where(db.locations.c.enterprise_id == enterprise_id)
    ):
        stores.setdefault(user_id, set()).add(location_id)
    return {m.id: Person(m.id, m.name, m.role, frozenset(stores.get(m.id, ()))) for m in members}


def may_contact(actor: Person, other: Person) -> bool:
    if actor.id == other.id:
        return False
    shares_store = bool(actor.location_ids & other.location_ids)
    if actor.role == "admin":
        return True
    if actor.role == "district_manager":
        return shares_store or other.role in ("district_manager", "admin")
    if actor.role == "store_manager":
        return shares_store or other.role == "store_manager"
    if actor.role in STAFF_ROLES:
        return shares_store and other.role in (STAFF_ROLES | {"store_manager"})
    return False


def contacts(conn: Connection, enterprise_id: str, actor_id: str) -> tuple[Person | None, dict[str, Person]]:
    """The actor (None if not part of this enterprise) and everyone they may start a conversation with."""
    people = enterprise_people(conn, enterprise_id)
    actor = people.get(actor_id)
    if actor is None:
        return None, {}
    return actor, {pid: p for pid, p in people.items() if may_contact(actor, p)}


def can_create_group(role: str) -> bool:
    return role in GROUP_CREATORS
