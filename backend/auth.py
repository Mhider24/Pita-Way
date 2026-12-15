"""Server-side sign-in, sessions, and the request context every protected endpoint uses.

This moves the app's existing demo sign-in onto the server; it is not a new identity provider.
Replace password checks with the real provider (SRS Q3 / Q27) before any production deployment.
"""
from dataclasses import dataclass
from datetime import timedelta
import hashlib
import os
import secrets
from typing import Iterator

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel
from sqlalchemy import delete, func, insert, select
from sqlalchemy.engine import Connection

from backend import db
from backend.passwords import verify_password

COOKIE = "pw_session"
CSRF_HEADER = "x-requested-with"
CSRF_VALUE = "pita-way"
SESSION_HOURS = int(os.environ.get("SESSION_HOURS", "12"))
SESSION_CHANGED = "You signed in as someone else in another tab."


def local_demo() -> bool:
    engine = db.get_engine()
    return (db.is_demo() and engine.dialect.name == "sqlite"
            and engine.url.database == db.DEMO_DB.as_posix())


@dataclass(frozen=True)
class User:
    id: str
    name: str
    email: str
    role: str
    home_enterprise_id: str
    employee_id: str | None


@dataclass(frozen=True)
class Context:
    user: User
    enterprise_id: str


def get_conn() -> Iterator[Connection]:
    with db.get_engine().begin() as conn:
        yield conn


def require_csrf(request: Request) -> None:
    """State-changing requests must carry a custom header, which cross-site forms cannot send."""
    if request.method not in ("GET", "HEAD", "OPTIONS") and request.headers.get(CSRF_HEADER) != CSRF_VALUE:
        raise HTTPException(403, "Missing request header.")


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _user_from_row(row) -> User:
    return User(row.id, row.name, row.email, row.role, row.enterprise_id, row.employee_id)


def current_user(request: Request, conn: Connection = Depends(get_conn)) -> User:
    token = request.cookies.get(COOKIE)
    if not token:
        raise HTTPException(401, "Sign in to continue.")
    row = conn.execute(
        select(db.users)
        .join(db.sessions, db.sessions.c.user_id == db.users.c.id)
        .where(db.sessions.c.token_hash == _token_hash(token), db.sessions.c.expires_at > db.utcnow())
    ).first()
    if row is None or not row.active or (not db.is_demo() and row.email.endswith(".example")):
        raise HTTPException(401, "Your session has ended. Sign in again.")
    # Browser tabs share one session cookie. A tab still showing an account that another tab has
    # since signed out of says which account it expects, so it can't act under the new one by mistake.
    expected = request.headers.get("x-session-user") or request.query_params.get("user")
    if expected and expected != row.id:
        raise HTTPException(409, SESSION_CHANGED)
    return _user_from_row(row)


def enterprise_ids(conn: Connection, user_id: str) -> list[str]:
    return list(conn.execute(
        select(db.user_enterprises.c.enterprise_id).where(db.user_enterprises.c.user_id == user_id)
        .order_by(db.user_enterprises.c.enterprise_id)
    ).scalars())


def request_context(request: Request, user: User = Depends(current_user), conn: Connection = Depends(get_conn)) -> Context:
    """The enterprise a request acts in, checked against the account's enterprise assignments.

    Sent as the X-Enterprise header (or `enterprise` query parameter for event streams).
    Every messaging query is then filtered to this enterprise.
    """
    wanted = request.headers.get("x-enterprise") or request.query_params.get("enterprise") or user.home_enterprise_id
    if wanted not in enterprise_ids(conn, user.id):
        raise HTTPException(403, "You don't have access to this enterprise.")
    return Context(user, wanted)


router = APIRouter(prefix="/api/auth", dependencies=[Depends(require_csrf)])


@router.get("/mode")
def mode() -> dict:
    return {"demo": local_demo()}


class SignIn(BaseModel):
    email: str
    password: str = ""


def _me(conn: Connection, user: User) -> dict:
    allowed = enterprise_ids(conn, user.id)
    enterprise_rows = conn.execute(
        select(db.enterprises).where(db.enterprises.c.id.in_(allowed)).order_by(db.enterprises.c.name)
    ).all()
    location_rows = conn.execute(
        select(db.locations.c.id, db.locations.c.enterprise_id)
        .join(db.user_locations, db.user_locations.c.location_id == db.locations.c.id)
        .where(db.user_locations.c.user_id == user.id, db.locations.c.enterprise_id.in_(allowed))
    ).all()
    return {
        "user": {
            "id": user.id, "name": user.name, "signInReference": user.email, "role": user.role, "active": True,
            **({"employeeId": user.employee_id} if user.employee_id else {}),
        },
        "homeEnterpriseId": user.home_enterprise_id,
        "enterprises": [{"id": r.id, "name": r.name} for r in enterprise_rows],
        "locations": [{"locationId": r.id, "enterpriseId": r.enterprise_id} for r in location_rows],
    }


@router.post("/sign-in")
def sign_in(body: SignIn, request: Request, response: Response, conn: Connection = Depends(get_conn)) -> dict:
    row = conn.execute(select(db.users).where(func.lower(db.users.c.email) == body.email.strip().lower())).first()
    # Only the dedicated classroom DB accepts a blank password for its fictional accounts.
    demo_user = row is not None and row.email.endswith(".example")
    quick_start = demo_user and not body.password and local_demo()
    password_ok = row is not None and (quick_start or (
        (db.is_demo() or not demo_user) and verify_password(body.password, row.password_hash)
    ))
    # Same message for an unknown email and a wrong password, so accounts can't be probed.
    if not password_ok:
        raise HTTPException(401, "Incorrect email or password.")
    if not row.active:
        raise HTTPException(403, "This account is inactive. Contact an administrator.")

    now = db.utcnow()
    token = secrets.token_urlsafe(32)
    conn.execute(delete(db.sessions).where(db.sessions.c.expires_at <= now))
    conn.execute(insert(db.sessions).values(
        token_hash=_token_hash(token), user_id=row.id, created_at=now, expires_at=now + timedelta(hours=SESSION_HOURS),
    ))
    response.set_cookie(
        COOKIE, token, max_age=SESSION_HOURS * 3600, httponly=True, samesite="lax",
        secure=request.url.scheme == "https", path="/",
    )
    return _me(conn, _user_from_row(row))


@router.post("/sign-out")
def sign_out(request: Request, response: Response, conn: Connection = Depends(get_conn)) -> dict:
    token = request.cookies.get(COOKIE)
    if token:
        conn.execute(delete(db.sessions).where(db.sessions.c.token_hash == _token_hash(token)))
    response.delete_cookie(COOKIE, path="/")
    return {"ok": True}


@router.get("/me")
def me(user: User = Depends(current_user), conn: Connection = Depends(get_conn)) -> dict:
    return _me(conn, user)
