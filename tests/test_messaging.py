"""Messaging permissions, enterprise isolation and persistence, exercised through the HTTP API.

Run from the repository root:  python -m pytest tests
Each test signs in real seeded accounts against a fresh SQLite database.
"""
import asyncio
import secrets

from fastapi.testclient import TestClient
import pytest
from sqlalchemy import select

from backend import db
from backend.events import Broker
from backend.seed import seed_database
from forecasting.api import app

PASSWORD = secrets.token_urlsafe(24)
HEADERS = {"X-Requested-With": "pita-way"}


@pytest.fixture
def engine(tmp_path):
    engine = db.make_engine(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    seed_database(engine, PASSWORD)
    db.set_engine(engine)
    yield engine
    engine.dispose()


@pytest.fixture
def login(engine):
    clients = []

    def _login(user_id: str, enterprise: str | None = None) -> TestClient:
        with engine.connect() as conn:
            email = conn.execute(select(db.users.c.email).where(db.users.c.id == user_id)).scalar_one()
        client = TestClient(app)
        client.__enter__()
        clients.append(client)
        client.headers.update(HEADERS)
        response = client.post("/api/auth/sign-in", json={"email": email, "password": PASSWORD})
        assert response.status_code == 200, response.text
        if enterprise:
            client.headers["X-Enterprise"] = enterprise
        return client

    yield _login
    for client in clients:
        client.__exit__(None, None, None)


def ids(people):
    return {p["id"] for p in people}


def dm(client, user_id):
    response = client.post("/api/chat/conversations", json={"kind": "direct", "userId": user_id})
    assert response.status_code == 200, response.text
    return response.json()


def send(client, conversation_id, body="Hello"):
    response = client.post(f"/api/chat/conversations/{conversation_id}/messages", json={"body": body})
    assert response.status_code == 200, response.text
    return response.json()


# Seeded accounts used below (see src/data/org-seed.json):
CREW_101 = "u-crew-101"         # Caleb Khalil, crew at Clarkston (pw-101)
LEAD_101 = "u-sl-101"           # Leo Brooks, shift lead at Clarkston
SM_101 = "u-sm-101"             # Sarah Jenkins, store manager of Clarkston
SM_104 = "u-sm-104"             # Marcus Vance, store manager of Birmingham and Troy
CREW_104 = "u-pw-104-e4"        # crew at Birmingham (pw-104)
PW_DM = "u-dm"                  # Pita Way district manager, all Pita Way stores
ADMIN = "u-admin"               # administrator of both enterprises
HG_DM = "u-hg-dm"               # Hummus and Garlic district manager: Dearborn and Ann Arbor only
HG_CREW_201 = "u-hg-201-e2"
HG_CREW_204 = "u-hg-204-e2"
HG_CREW_207 = "u-hg-207-e2"     # Southfield: not one of the H&G district manager's stores
HG_SM_207 = "u-hg-sm-207"


# 1. A Pita Way employee can message coworkers and their manager.
def test_employee_messages_coworkers_and_manager(login):
    caleb = login(CREW_101)
    contacts = ids(caleb.get("/api/chat/directory").json())
    assert {SM_101, LEAD_101} <= contacts
    assert SM_104 not in contacts and CREW_104 not in contacts
    assert all(not c.startswith("u-hg") for c in contacts)
    conversation = dm(caleb, SM_101)
    send(caleb, conversation["id"], "Can I swap Saturday?")
    send(caleb, dm(caleb, LEAD_101)["id"], "Running 5 minutes late")


# 2. A Pita Way employee cannot reach another branch's conversations.
def test_employee_cannot_access_other_branch(login):
    marcus, caleb = login(SM_104), login(CREW_101)
    other = dm(marcus, CREW_104)
    send(marcus, other["id"], "Birmingham only")
    assert caleb.get(f"/api/chat/conversations/{other['id']}").status_code == 404
    assert caleb.get(f"/api/chat/conversations/{other['id']}/messages").status_code == 404
    assert caleb.post(f"/api/chat/conversations/{other['id']}/messages", json={"body": "hi"}).status_code == 404
    assert caleb.post("/api/chat/conversations", json={"kind": "direct", "userId": CREW_104}).status_code == 403
    assert other["id"] not in ids(caleb.get("/api/chat/conversations").json())


# 3. A store manager can message every employee at their store.
def test_store_manager_reaches_whole_store(login, engine):
    with engine.connect() as conn:
        clarkston = set(conn.execute(
            select(db.user_locations.c.user_id).where(db.user_locations.c.location_id == "pw-101")
        ).scalars())
    sarah = login(SM_101)
    contacts = ids(sarah.get("/api/chat/directory").json())
    assert clarkston - {SM_101} <= contacts
    staff = sorted(u for u in clarkston if u.startswith("u-pw-101") or u in (CREW_101, LEAD_101))
    group = sarah.post("/api/chat/conversations", json={"kind": "group", "title": "Clarkston team", "memberIds": staff})
    assert group.status_code == 200, group.text
    assert len(group.json()["members"]) == len(staff) + 1


# 4. A district manager communicates across their assigned stores, and only those.
def test_district_manager_limited_to_assigned_stores(login):
    nour = login(HG_DM)
    contacts = ids(nour.get("/api/chat/directory").json())
    assert {HG_CREW_201, HG_CREW_204} <= contacts
    assert HG_CREW_207 not in contacts and HG_SM_207 not in contacts
    group = nour.post("/api/chat/conversations", json={"kind": "group", "title": "Dearborn + Ann Arbor", "memberIds": [HG_CREW_201, HG_CREW_204]})
    assert group.status_code == 200, group.text
    blocked = nour.post("/api/chat/conversations", json={"kind": "group", "title": "x", "memberIds": [HG_CREW_201, HG_CREW_207]})
    assert blocked.status_code == 403
    assert nour.post("/api/chat/conversations", json={"kind": "direct", "userId": HG_CREW_207}).status_code == 403


# 5 + 6. An administrator switches enterprises; directory and conversations change with it.
def test_admin_switches_enterprise(login):
    admin = login(ADMIN)
    me = admin.get("/api/auth/me").json()
    assert {e["id"] for e in me["enterprises"]} == {"pw", "hg"}

    pw_dir = ids(admin.get("/api/chat/directory", headers={"X-Enterprise": "pw"}).json())
    hg_dir = ids(admin.get("/api/chat/directory", headers={"X-Enterprise": "hg"}).json())
    assert SM_101 in pw_dir and HG_DM not in pw_dir
    assert HG_DM in hg_dir and SM_101 not in hg_dir

    hg_conv = admin.post("/api/chat/conversations", json={"kind": "direct", "userId": HG_DM}, headers={"X-Enterprise": "hg"}).json()
    pw_conv = admin.post("/api/chat/conversations", json={"kind": "direct", "userId": SM_101}, headers={"X-Enterprise": "pw"}).json()
    pw_list = ids(admin.get("/api/chat/conversations", headers={"X-Enterprise": "pw"}).json())
    hg_list = ids(admin.get("/api/chat/conversations", headers={"X-Enterprise": "hg"}).json())
    assert pw_conv["id"] in pw_list and hg_conv["id"] not in pw_list
    assert hg_conv["id"] in hg_list and pw_conv["id"] not in hg_list
    # A conversation can't be read through the other enterprise.
    assert admin.get(f"/api/chat/conversations/{hg_conv['id']}/messages", headers={"X-Enterprise": "pw"}).status_code == 404


# 7. Hummus and Garlic employees cannot access Pita Way.
def test_hg_employee_cannot_access_pita_way(login):
    sarah, hg = login(SM_101), login(HG_CREW_201)
    conversation = dm(sarah, CREW_101)
    assert hg.get("/api/chat/directory", headers={"X-Enterprise": "pw"}).status_code == 403
    assert hg.get("/api/chat/conversations", headers={"X-Enterprise": "pw"}).status_code == 403
    assert hg.get(f"/api/chat/conversations/{conversation['id']}").status_code == 404
    assert hg.post("/api/chat/conversations", json={"kind": "direct", "userId": CREW_101}).status_code == 403
    assert all(not c.startswith(("u-pw", "u-sm", "u-crew", "u-sl", "u-dm")) for c in ids(hg.get("/api/chat/directory").json()))


# 8. Changing URLs or API requests doesn't bypass the checks.
def test_tampered_requests_are_rejected(login, engine):
    sarah, caleb, leo = login(SM_101), login(CREW_101), login(LEAD_101)
    conversation = dm(sarah, CREW_101)
    message = send(sarah, conversation["id"], "Original")
    other = dm(sarah, LEAD_101)
    other_message = send(sarah, other["id"], "For Leo")

    assert caleb.patch(f"/api/chat/messages/{message['id']}", json={"body": "Edited by Caleb"}).status_code == 403
    assert caleb.delete(f"/api/chat/messages/{message['id']}").status_code == 403
    assert caleb.patch(f"/api/chat/messages/{other_message['id']}", json={"body": "x"}).status_code == 404
    assert caleb.post(f"/api/chat/conversations/{other['id']}/read", json={"messageId": other_message["id"]}).status_code == 404
    reply = caleb.post(f"/api/chat/conversations/{conversation['id']}/messages", json={"body": "hi", "replyToId": other_message["id"]})
    assert reply.status_code == 422
    # Crew can't create groups or add themselves to one.
    assert caleb.post("/api/chat/conversations", json={"kind": "group", "title": "x", "memberIds": [LEAD_101]}).status_code == 403
    group = sarah.post("/api/chat/conversations", json={"kind": "group", "title": "Leads", "memberIds": [LEAD_101]}).json()
    assert caleb.post(f"/api/chat/conversations/{group['id']}/members", json={"userIds": [CREW_101]}).status_code == 404
    assert leo.post(f"/api/chat/conversations/{group['id']}/members", json={"userIds": [CREW_101]}).status_code == 403
    # Moderation endpoints are for administrators only.
    assert caleb.get("/api/chat/admin/conversations").status_code == 403
    # No session, no data; state-changing requests need the custom header.
    anonymous = TestClient(app)
    assert anonymous.get("/api/chat/conversations").status_code == 401
    no_header = caleb.post(f"/api/chat/conversations/{conversation['id']}/messages", json={"body": "x"}, headers={"X-Requested-With": ""})
    assert no_header.status_code == 403
    assert caleb.get("/api/chat/conversations", headers={"X-Enterprise": "nope"}).status_code == 403


# 9. Messages persist after signing out and back in.
def test_messages_persist_across_sessions(login):
    sarah = login(SM_101)
    conversation = dm(sarah, CREW_101)
    send(sarah, conversation["id"], "Persist me")
    assert sarah.post("/api/auth/sign-out").status_code == 200
    assert sarah.get("/api/chat/conversations").status_code == 401
    again = login(SM_101)
    bodies = [m["body"] for m in again.get(f"/api/chat/conversations/{conversation['id']}/messages").json()["messages"]]
    assert bodies == ["Persist me"]


# 10. Unread counts, read receipts and notifications update correctly.
def test_unread_counts_and_notifications(login):
    sarah, caleb = login(SM_101), login(CREW_101)
    conversation = dm(sarah, CREW_101)
    send(sarah, conversation["id"], "One")
    last = send(sarah, conversation["id"], "Two")

    listed = {c["id"]: c for c in caleb.get("/api/chat/conversations").json()}
    assert listed[conversation["id"]]["unread"] == 2
    notes = caleb.get("/api/chat/notifications").json()
    assert notes["unread"] == 2 and notes["items"][0]["kind"] == "message" and notes["items"][0]["actorRole"] == "store_manager"

    assert caleb.post(f"/api/chat/conversations/{conversation['id']}/read", json={"messageId": last["id"]}).status_code == 200
    listed = {c["id"]: c for c in caleb.get("/api/chat/conversations").json()}
    assert listed[conversation["id"]]["unread"] == 0
    assert caleb.get("/api/chat/notifications").json()["unread"] == 0
    # Sarah sees Caleb's read position (read receipt).
    members = {mbr["id"]: mbr for mbr in sarah.get(f"/api/chat/conversations/{conversation['id']}").json()["members"]}
    assert members[CREW_101]["lastReadMessageId"] == last["id"]

    group = sarah.post("/api/chat/conversations", json={"kind": "group", "title": "Close crew", "memberIds": [CREW_101, LEAD_101]}).json()
    kinds = [(i["kind"], i["conversationId"]) for i in caleb.get("/api/chat/notifications").json()["items"]]
    assert ("added_to_group", group["id"]) in kinds

    # Replying in a conversation clears your notifications for it.
    send(sarah, conversation["id"], "Three")
    assert caleb.get("/api/chat/notifications").json()["unread"] == 2  # group invite + "Three"
    send(caleb, conversation["id"], "On it")
    assert caleb.get("/api/chat/notifications").json()["unread"] == 1  # only the group invite


# 11. Groups respect enterprise and store permissions.
def test_groups_respect_permissions(login):
    sarah = login(SM_101)
    assert sarah.post("/api/chat/conversations", json={"kind": "group", "title": "x", "memberIds": [CREW_104]}).status_code == 403
    assert sarah.post("/api/chat/conversations", json={"kind": "group", "title": "x", "memberIds": [HG_CREW_201]}).status_code == 403
    group = sarah.post("/api/chat/conversations", json={"kind": "group", "title": "Clarkston", "memberIds": [CREW_101]}).json()
    assert sarah.post(f"/api/chat/conversations/{group['id']}/members", json={"userIds": [CREW_104]}).status_code == 403
    assert sarah.post(f"/api/chat/conversations/{group['id']}/members", json={"userIds": [LEAD_101]}).status_code == 200


def test_direct_conversations_are_not_duplicated(login):
    sarah, caleb = login(SM_101), login(CREW_101)
    assert dm(sarah, CREW_101)["id"] == dm(caleb, SM_101)["id"] == dm(sarah, CREW_101)["id"]


def test_admin_moderation_is_read_only_and_audited(login, engine):
    sarah, admin = login(SM_101), login(ADMIN, "pw")
    conversation = dm(sarah, CREW_101)
    send(sarah, conversation["id"], "Private")
    listed = ids(admin.get("/api/chat/admin/conversations").json())
    assert conversation["id"] in listed
    page = admin.get(f"/api/chat/admin/conversations/{conversation['id']}/messages")
    assert page.status_code == 200 and page.json()["messages"][0]["body"] == "Private"
    # Read-only: the regular endpoints still treat the admin as a non-member.
    assert admin.post(f"/api/chat/conversations/{conversation['id']}/messages", json={"body": "x"}).status_code == 404
    with engine.connect() as conn:
        actions = conn.execute(select(db.audit_log.c.action, db.audit_log.c.actor_id)).all()
    assert ("moderation.read", ADMIN) in actions


def test_sign_in_rules(engine):
    client = TestClient(app)
    client.headers.update(HEADERS)
    assert client.post("/api/auth/sign-in", json={"email": "sarah.jenkins@pitaway.example", "password": "wrong"}).status_code == 401
    assert client.post("/api/auth/sign-in", json={"email": "nobody@pitaway.example", "password": PASSWORD}).status_code == 401
    inactive = client.post("/api/auth/sign-in", json={"email": "tariq.almansoor@pitaway.example", "password": PASSWORD})
    assert inactive.status_code == 403


def test_stale_tab_cannot_act_as_the_new_account(login):
    sarah = login(SM_101)
    conversation = dm(sarah, CREW_101)
    # Another tab in the same browser signs in as Caleb; the cookie now belongs to Caleb.
    sarah.post("/api/auth/sign-in", json={"email": "caleb.khalil@pitaway.example", "password": PASSWORD})
    stale = sarah.post(f"/api/chat/conversations/{conversation['id']}/messages", json={"body": "hi"}, headers={"X-Session-User": SM_101})
    assert stale.status_code == 409
    current = sarah.get(f"/api/chat/conversations/{conversation['id']}/messages", headers={"X-Session-User": CREW_101})
    assert current.status_code == 200 and current.json()["messages"] == []


def test_events_stay_in_their_enterprise():
    async def scenario():
        broker = Broker()
        pw_queue = broker.subscribe("u-admin", "pw")
        hg_queue = broker.subscribe("u-admin", "hg")
        broker.publish(["u-admin"], "hg", {"type": "message", "conversationId": 1})
        await asyncio.sleep(0)
        assert hg_queue.qsize() == 1 and pw_queue.qsize() == 0
        assert broker.online(["u-admin", "u-other"], "pw") == {"u-admin"}
        broker.unsubscribe("u-admin", pw_queue)
        assert broker.online(["u-admin"], "pw") == set()

    asyncio.run(scenario())
