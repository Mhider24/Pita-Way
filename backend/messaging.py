"""Internal messaging API: directory, conversations, messages, read state, notifications, events.

Every endpoint runs in a request Context (signed-in user + an enterprise they are assigned to), and
every query is filtered to that enterprise. Conversations are only returned to their members;
administrators can additionally open conversations read-only through /admin endpoints, which are
recorded in the audit log.
"""
import asyncio
from typing import Literal
import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import and_, delete, func, insert, select, update
from sqlalchemy.engine import Connection
from sqlalchemy.exc import IntegrityError

from backend import access, db
from backend.auth import Context, current_user, get_conn, request_context, require_csrf
from backend.events import broker

router = APIRouter(prefix="/api/chat", dependencies=[Depends(require_csrf)])

MAX_BODY = 4000
PAGE = 50

c, m, msg, n = db.conversations.c, db.conversation_members.c, db.messages.c, db.notifications.c


# --- Helpers ----------------------------------------------------------------

def _not_found() -> HTTPException:
    # Same answer whether the conversation doesn't exist, is in another enterprise, or isn't yours.
    return HTTPException(404, "Conversation not found.")


def _load(conn: Connection, ctx: Context, conversation_id: int, *, moderate: bool = False):
    """The conversation and the caller's membership row; 404 unless the caller may see it."""
    conv = conn.execute(
        select(db.conversations).where(c.id == conversation_id, c.enterprise_id == ctx.enterprise_id)
    ).first()
    if conv is None:
        raise _not_found()
    member = conn.execute(
        select(db.conversation_members).where(m.conversation_id == conversation_id, m.user_id == ctx.user.id)
    ).first()
    if member is None and not (moderate and ctx.user.role == "admin"):
        raise _not_found()
    return conv, member


def _members(conn: Connection, conversation_ids: list[int]) -> dict[int, list]:
    out: dict[int, list] = {cid: [] for cid in conversation_ids}
    if not conversation_ids:
        return out
    rows = conn.execute(
        select(m.conversation_id, m.last_read_message_id, db.users.c.id, db.users.c.name, db.users.c.role)
        .join(db.users, db.users.c.id == m.user_id)
        .where(m.conversation_id.in_(conversation_ids))
        .order_by(db.users.c.name)
    ).all()
    for r in rows:
        out[r.conversation_id].append(r)
    return out


def _serialize(conn: Connection, ctx: Context, convs: list, *, with_unread: bool = True) -> list[dict]:
    ids = [cv.id for cv in convs]
    members = _members(conn, ids)
    unread: dict[int, int] = {}
    if with_unread and ids:
        unread = dict(conn.execute(
            select(msg.conversation_id, func.count())
            .join(db.conversation_members, and_(m.conversation_id == msg.conversation_id, m.user_id == ctx.user.id))
            .where(
                msg.conversation_id.in_(ids), msg.id > m.last_read_message_id,
                msg.sender_id != ctx.user.id, msg.deleted_at.is_(None),
            )
            .group_by(msg.conversation_id)
        ).all())
    last: dict[int, object] = {}
    if ids:
        latest = (
            select(msg.conversation_id, func.max(msg.id).label("id"))
            .where(msg.conversation_id.in_(ids)).group_by(msg.conversation_id).subquery()
        )
        for r in conn.execute(
            select(msg.id, msg.conversation_id, msg.body, msg.sender_id, msg.created_at, msg.deleted_at, db.users.c.name)
            .join(latest, latest.c.id == msg.id)
            .join(db.users, db.users.c.id == msg.sender_id)
        ):
            last[r.conversation_id] = r
    everyone = {r.id for rows in members.values() for r in rows}
    online = broker.online(everyone, ctx.enterprise_id)

    result = []
    for cv in convs:
        people = members[cv.id]
        others = [p for p in people if p.id != ctx.user.id]
        if cv.kind == "group":
            name = cv.title
        else:
            # Members see the other person; an administrator reviewing it sees both.
            name = " & ".join(p.name for p in others) if others else "Conversation"
        lm = last.get(cv.id)
        result.append({
            "id": cv.id,
            "kind": cv.kind,
            "title": cv.title,
            "name": name,
            "createdBy": cv.created_by,
            "lastMessageAt": db.iso(cv.last_message_at),
            "unread": unread.get(cv.id, 0),
            "isMember": any(p.id == ctx.user.id for p in people),
            "members": [
                {"id": p.id, "name": p.name, "role": p.role, "online": p.id in online, "lastReadMessageId": p.last_read_message_id}
                for p in people
            ],
            "lastMessage": None if lm is None else {
                "id": lm.id, "senderId": lm.sender_id, "senderName": lm.name, "createdAt": db.iso(lm.created_at),
                "deleted": lm.deleted_at is not None, "body": None if lm.deleted_at is not None else lm.body,
            },
        })
    return result


def _member_ids(conn: Connection, conversation_id: int) -> list[str]:
    return list(conn.execute(select(m.user_id).where(m.conversation_id == conversation_id)).scalars())


def _audit(conn: Connection, ctx: Context, action: str, conversation_id: int | None, detail: str = "") -> None:
    conn.execute(insert(db.audit_log).values(
        actor_id=ctx.user.id, enterprise_id=ctx.enterprise_id, action=action,
        conversation_id=conversation_id, detail=detail[:400], created_at=db.utcnow(),
    ))


def _clean_body(text: str) -> str:
    body = text.strip()
    if not body:
        raise HTTPException(422, "Write a message first.")
    if len(body) > MAX_BODY:
        raise HTTPException(422, f"Messages can be up to {MAX_BODY} characters.")
    return body


# --- Directory ----------------------------------------------------------------

@router.get("/directory")
def directory(q: str = "", ctx: Context = Depends(request_context), conn: Connection = Depends(get_conn)) -> list[dict]:
    """People the caller may start a conversation with, in the current enterprise only."""
    _, allowed = access.contacts(conn, ctx.enterprise_id, ctx.user.id)
    store_names = dict(conn.execute(
        select(db.locations.c.id, db.locations.c.name).where(db.locations.c.enterprise_id == ctx.enterprise_id)
    ).all())
    online = broker.online(allowed.keys(), ctx.enterprise_id)
    needle = q.strip().lower()
    people = [p for p in allowed.values() if not needle or needle in p.name.lower()]
    return [
        {"id": p.id, "name": p.name, "role": p.role, "online": p.id in online,
         "locations": sorted(store_names[l] for l in p.location_ids if l in store_names)}
        for p in sorted(people, key=lambda p: p.name)
    ]


# --- Conversations ------------------------------------------------------------

@router.get("/conversations")
def list_conversations(ctx: Context = Depends(request_context), conn: Connection = Depends(get_conn)) -> list[dict]:
    convs = conn.execute(
        select(db.conversations)
        .join(db.conversation_members, m.conversation_id == c.id)
        .where(m.user_id == ctx.user.id, c.enterprise_id == ctx.enterprise_id)
        .order_by(c.last_message_at.desc())
    ).all()
    return _serialize(conn, ctx, convs)


class NewConversation(BaseModel):
    kind: Literal["direct", "group"]
    userId: str | None = None
    title: str | None = Field(default=None, max_length=120)
    memberIds: list[str] = Field(default_factory=list, max_length=200)


@router.post("/conversations")
def create_conversation(body: NewConversation, ctx: Context = Depends(request_context), conn: Connection = Depends(get_conn)) -> dict:
    actor, allowed = access.contacts(conn, ctx.enterprise_id, ctx.user.id)
    if actor is None:
        raise HTTPException(403, "You don't have access to this enterprise.")
    now = db.utcnow()

    if body.kind == "direct":
        if not body.userId or body.userId not in allowed:
            raise HTTPException(403, "You can't start a conversation with this person.")
        pair = sorted([ctx.user.id, body.userId])
        key = f"direct:{ctx.enterprise_id}:{pair[0]}|{pair[1]}"
        existing = conn.execute(select(db.conversations).where(c.pair_key == key)).first()
        if existing is None:
            try:
                cid = conn.execute(insert(db.conversations).values(
                    enterprise_id=ctx.enterprise_id, kind="direct", title=None, pair_key=key,
                    created_by=ctx.user.id, created_at=now, last_message_at=now,
                )).inserted_primary_key[0]
            except IntegrityError as error:
                # The other person opened the same conversation at this moment; retrying returns theirs.
                raise HTTPException(409, "This conversation was just created. Try again.") from error
            conn.execute(insert(db.conversation_members), [
                {"conversation_id": cid, "user_id": uid, "added_by": ctx.user.id, "joined_at": now, "last_read_message_id": 0}
                for uid in pair
            ])
            existing = conn.execute(select(db.conversations).where(c.id == cid)).first()
        return _serialize(conn, ctx, [existing])[0]

    if not access.can_create_group(actor.role):
        raise HTTPException(403, "Your role can't create group conversations.")
    title = (body.title or "").strip()
    if not title:
        raise HTTPException(422, "Give the group a name.")
    member_ids = sorted(set(body.memberIds) - {ctx.user.id})
    if not member_ids:
        raise HTTPException(422, "Add at least one person to the group.")
    if any(uid not in allowed for uid in member_ids):
        raise HTTPException(403, "One or more people can't be added to your groups.")
    cid = conn.execute(insert(db.conversations).values(
        enterprise_id=ctx.enterprise_id, kind="group", title=title, pair_key=f"group:{uuid.uuid4().hex}",
        created_by=ctx.user.id, created_at=now, last_message_at=now,
    )).inserted_primary_key[0]
    conn.execute(insert(db.conversation_members), [
        {"conversation_id": cid, "user_id": uid, "added_by": ctx.user.id, "joined_at": now, "last_read_message_id": 0}
        for uid in [ctx.user.id, *member_ids]
    ])
    conn.execute(insert(db.notifications), [
        {"user_id": uid, "enterprise_id": ctx.enterprise_id, "kind": "added_to_group", "conversation_id": cid,
         "message_id": None, "actor_id": ctx.user.id, "created_at": now, "read_at": None}
        for uid in member_ids
    ])
    conv = conn.execute(select(db.conversations).where(c.id == cid)).first()
    broker.publish(member_ids, ctx.enterprise_id, {"type": "added_to_group", "conversationId": cid, "actorName": ctx.user.name, "title": title})
    return _serialize(conn, ctx, [conv])[0]


@router.get("/conversations/{conversation_id}")
def get_conversation(conversation_id: int, ctx: Context = Depends(request_context), conn: Connection = Depends(get_conn)) -> dict:
    conv, _ = _load(conn, ctx, conversation_id)
    return _serialize(conn, ctx, [conv])[0]


def _message_page(conn: Connection, conversation_id: int, before: int | None, limit: int) -> dict:
    query = select(msg.id, msg.sender_id, msg.body, msg.reply_to_id, msg.created_at, msg.edited_at, msg.deleted_at, db.users.c.name) \
        .join(db.users, db.users.c.id == msg.sender_id).where(msg.conversation_id == conversation_id)
    if before:
        query = query.where(msg.id < before)
    rows = conn.execute(query.order_by(msg.id.desc()).limit(limit + 1)).all()
    has_more = len(rows) > limit
    rows = list(reversed(rows[:limit]))
    reply_ids = {r.reply_to_id for r in rows if r.reply_to_id}
    replies = {}
    if reply_ids:
        replies = {r.id: r for r in conn.execute(
            select(msg.id, msg.body, msg.deleted_at, db.users.c.name)
            .join(db.users, db.users.c.id == msg.sender_id)
            .where(msg.id.in_(reply_ids), msg.conversation_id == conversation_id)
        )}

    def reply(rid):
        r = replies.get(rid)
        if r is None:
            return None
        return {"id": r.id, "senderName": r.name, "deleted": r.deleted_at is not None,
                "body": None if r.deleted_at is not None else r.body[:200]}

    return {
        "hasMore": has_more,
        "messages": [
            {"id": r.id, "senderId": r.sender_id, "senderName": r.name, "createdAt": db.iso(r.created_at),
             "editedAt": db.iso(r.edited_at), "deleted": r.deleted_at is not None,
             "body": None if r.deleted_at is not None else r.body,
             "replyTo": reply(r.reply_to_id) if r.reply_to_id else None}
            for r in rows
        ],
    }


@router.get("/conversations/{conversation_id}/messages")
def list_messages(
    conversation_id: int, before: int | None = None, limit: int = Query(PAGE, ge=1, le=100),
    ctx: Context = Depends(request_context), conn: Connection = Depends(get_conn),
) -> dict:
    _load(conn, ctx, conversation_id)
    return _message_page(conn, conversation_id, before, limit)


class NewMessage(BaseModel):
    body: str = Field(max_length=MAX_BODY * 2)
    replyToId: int | None = None


@router.post("/conversations/{conversation_id}/messages")
def send_message(conversation_id: int, body: NewMessage, ctx: Context = Depends(request_context), conn: Connection = Depends(get_conn)) -> dict:
    conv, member = _load(conn, ctx, conversation_id)
    text = _clean_body(body.body)
    if body.replyToId is not None:
        exists = conn.execute(select(msg.id).where(msg.id == body.replyToId, msg.conversation_id == conversation_id)).first()
        if exists is None:
            raise HTTPException(422, "The message you're replying to isn't in this conversation.")
    now = db.utcnow()
    mid = conn.execute(insert(db.messages).values(
        conversation_id=conversation_id, sender_id=ctx.user.id, body=text, reply_to_id=body.replyToId, created_at=now,
    )).inserted_primary_key[0]
    conn.execute(update(db.conversations).where(c.id == conversation_id).values(last_message_at=now))
    conn.execute(update(db.conversation_members)
                 .where(m.conversation_id == conversation_id, m.user_id == ctx.user.id)
                 .values(last_read_message_id=mid))
    # Replying means the sender has seen the conversation, so its notifications are read too.
    conn.execute(update(db.notifications)
                 .where(n.user_id == ctx.user.id, n.conversation_id == conversation_id, n.read_at.is_(None))
                 .values(read_at=now))
    recipients = [uid for uid in _member_ids(conn, conversation_id) if uid != ctx.user.id]
    if recipients:
        conn.execute(insert(db.notifications), [
            {"user_id": uid, "enterprise_id": ctx.enterprise_id, "kind": "message", "conversation_id": conversation_id,
             "message_id": mid, "actor_id": ctx.user.id, "created_at": now, "read_at": None}
            for uid in recipients
        ])
    broker.publish([*recipients, ctx.user.id], ctx.enterprise_id, {
        "type": "message", "conversationId": conversation_id, "messageId": mid,
        "senderId": ctx.user.id, "senderName": ctx.user.name, "senderRole": ctx.user.role,
        "conversationName": conv.title if conv.kind == "group" else ctx.user.name, "preview": text[:120],
    })
    return _message_page(conn, conversation_id, mid + 1, 1)["messages"][0]


class EditMessage(BaseModel):
    body: str = Field(max_length=MAX_BODY * 2)


def _own_message(conn: Connection, ctx: Context, message_id: int):
    row = conn.execute(
        select(msg.id, msg.conversation_id, msg.sender_id, msg.deleted_at)
        .join(db.conversations, c.id == msg.conversation_id)
        .where(msg.id == message_id, c.enterprise_id == ctx.enterprise_id)
    ).first()
    if row is None:
        raise HTTPException(404, "Message not found.")
    _load(conn, ctx, row.conversation_id)
    if row.sender_id != ctx.user.id:
        raise HTTPException(403, "You can only change your own messages.")
    if row.deleted_at is not None:
        raise HTTPException(409, "This message was deleted.")
    return row


@router.patch("/messages/{message_id}")
def edit_message(message_id: int, body: EditMessage, ctx: Context = Depends(request_context), conn: Connection = Depends(get_conn)) -> dict:
    row = _own_message(conn, ctx, message_id)
    conn.execute(update(db.messages).where(msg.id == message_id).values(body=_clean_body(body.body), edited_at=db.utcnow()))
    broker.publish(_member_ids(conn, row.conversation_id), ctx.enterprise_id, {"type": "message_updated", "conversationId": row.conversation_id})
    return {"ok": True}


@router.delete("/messages/{message_id}")
def delete_message(message_id: int, ctx: Context = Depends(request_context), conn: Connection = Depends(get_conn)) -> dict:
    row = _own_message(conn, ctx, message_id)
    conn.execute(update(db.messages).where(msg.id == message_id).values(body="", deleted_at=db.utcnow()))
    broker.publish(_member_ids(conn, row.conversation_id), ctx.enterprise_id, {"type": "message_updated", "conversationId": row.conversation_id})
    return {"ok": True}


class MarkRead(BaseModel):
    messageId: int


@router.post("/conversations/{conversation_id}/read")
def mark_read(conversation_id: int, body: MarkRead, ctx: Context = Depends(request_context), conn: Connection = Depends(get_conn)) -> dict:
    _, member = _load(conn, ctx, conversation_id)
    newest = conn.execute(select(func.max(msg.id)).where(msg.conversation_id == conversation_id)).scalar() or 0
    target = min(body.messageId, newest)
    if target > member.last_read_message_id:
        conn.execute(update(db.conversation_members)
                     .where(m.conversation_id == conversation_id, m.user_id == ctx.user.id)
                     .values(last_read_message_id=target))
        broker.publish(_member_ids(conn, conversation_id), ctx.enterprise_id, {"type": "read", "conversationId": conversation_id, "userId": ctx.user.id})
    conn.execute(update(db.notifications)
                 .where(n.user_id == ctx.user.id, n.conversation_id == conversation_id, n.read_at.is_(None))
                 .values(read_at=db.utcnow()))
    return {"ok": True, "lastReadMessageId": max(target, member.last_read_message_id)}


class AddMembers(BaseModel):
    userIds: list[str] = Field(min_length=1, max_length=200)


@router.post("/conversations/{conversation_id}/members")
def add_members(conversation_id: int, body: AddMembers, ctx: Context = Depends(request_context), conn: Connection = Depends(get_conn)) -> dict:
    conv, _ = _load(conn, ctx, conversation_id)
    if conv.kind != "group":
        raise HTTPException(422, "People can only be added to group conversations.")
    actor, allowed = access.contacts(conn, ctx.enterprise_id, ctx.user.id)
    if actor is None or not access.can_create_group(actor.role):
        raise HTTPException(403, "Your role can't add people to groups.")
    current = set(_member_ids(conn, conversation_id))
    new_ids = sorted(set(body.userIds) - current)
    if any(uid not in allowed for uid in new_ids):
        raise HTTPException(403, "One or more people can't be added to your groups.")
    now = db.utcnow()
    if new_ids:
        conn.execute(insert(db.conversation_members), [
            {"conversation_id": conversation_id, "user_id": uid, "added_by": ctx.user.id, "joined_at": now, "last_read_message_id": 0}
            for uid in new_ids
        ])
        conn.execute(insert(db.notifications), [
            {"user_id": uid, "enterprise_id": ctx.enterprise_id, "kind": "added_to_group", "conversation_id": conversation_id,
             "message_id": None, "actor_id": ctx.user.id, "created_at": now, "read_at": None}
            for uid in new_ids
        ])
        broker.publish(new_ids, ctx.enterprise_id, {"type": "added_to_group", "conversationId": conversation_id, "actorName": ctx.user.name, "title": conv.title})
        broker.publish(current, ctx.enterprise_id, {"type": "conversation", "conversationId": conversation_id})
    return _serialize(conn, ctx, [conv])[0]


@router.delete("/conversations/{conversation_id}/members/{user_id}")
def remove_member(conversation_id: int, user_id: str, ctx: Context = Depends(request_context), conn: Connection = Depends(get_conn)) -> dict:
    conv, member = _load(conn, ctx, conversation_id, moderate=True)
    if conv.kind != "group":
        raise HTTPException(422, "Direct conversations always keep both people.")
    leaving = user_id == ctx.user.id
    if not (leaving or conv.created_by == ctx.user.id or ctx.user.role == "admin"):
        raise HTTPException(403, "Only the group's creator or an administrator can remove people.")
    current = _member_ids(conn, conversation_id)
    if user_id not in current:
        raise HTTPException(404, "That person isn't in this group.")
    conn.execute(delete(db.conversation_members).where(m.conversation_id == conversation_id, m.user_id == user_id))
    conn.execute(update(db.notifications)
                 .where(n.user_id == user_id, n.conversation_id == conversation_id, n.read_at.is_(None))
                 .values(read_at=db.utcnow()))
    if member is None:
        _audit(conn, ctx, "moderation.remove_member", conversation_id, f"Removed {user_id}")
    broker.publish(current, ctx.enterprise_id, {"type": "conversation", "conversationId": conversation_id})
    return {"ok": True}


# --- Notifications ------------------------------------------------------------

@router.get("/notifications")
def list_notifications(ctx: Context = Depends(request_context), conn: Connection = Depends(get_conn)) -> dict:
    actor = db.users.alias("actor")
    rows = conn.execute(
        select(n.id, n.kind, n.conversation_id, n.created_at, n.read_at, actor.c.name.label("actor_name"), actor.c.role.label("actor_role"),
               c.title, c.kind.label("conversation_kind"), msg.body, msg.deleted_at)
        .join(actor, actor.c.id == n.actor_id)
        .join(db.conversations, c.id == n.conversation_id)
        .outerjoin(db.messages, msg.id == n.message_id)
        # Only conversations the user is still part of.
        .join(db.conversation_members, and_(m.conversation_id == n.conversation_id, m.user_id == ctx.user.id))
        .where(n.user_id == ctx.user.id, n.enterprise_id == ctx.enterprise_id)
        .order_by(n.id.desc()).limit(20)
    ).all()
    unread = conn.execute(
        select(func.count()).select_from(db.notifications)
        .join(db.conversation_members, and_(m.conversation_id == n.conversation_id, m.user_id == ctx.user.id))
        .where(n.user_id == ctx.user.id, n.enterprise_id == ctx.enterprise_id, n.read_at.is_(None))
    ).scalar_one()
    return {
        "unread": unread,
        "items": [
            {"id": r.id, "kind": r.kind, "conversationId": r.conversation_id, "createdAt": db.iso(r.created_at),
             "read": r.read_at is not None, "actorName": r.actor_name, "actorRole": r.actor_role,
             "conversationName": r.title if r.conversation_kind == "group" else r.actor_name,
             "preview": None if r.body is None or r.deleted_at is not None else r.body[:120]}
            for r in rows
        ],
    }


class ReadNotifications(BaseModel):
    ids: list[int] | None = None


@router.post("/notifications/read")
def read_notifications(body: ReadNotifications, ctx: Context = Depends(request_context), conn: Connection = Depends(get_conn)) -> dict:
    query = update(db.notifications).where(n.user_id == ctx.user.id, n.enterprise_id == ctx.enterprise_id, n.read_at.is_(None))
    if body.ids is not None:
        query = query.where(n.id.in_(body.ids))
    conn.execute(query.values(read_at=db.utcnow()))
    return {"ok": True}


# --- Administrator moderation -------------------------------------------------

def _require_admin(ctx: Context) -> None:
    if ctx.user.role != "admin":
        raise HTTPException(403, "Administrators only.")


@router.get("/admin/conversations")
def admin_conversations(ctx: Context = Depends(request_context), conn: Connection = Depends(get_conn)) -> list[dict]:
    _require_admin(ctx)
    convs = conn.execute(
        select(db.conversations).where(c.enterprise_id == ctx.enterprise_id).order_by(c.last_message_at.desc()).limit(200)
    ).all()
    return _serialize(conn, ctx, convs, with_unread=False)


@router.get("/admin/conversations/{conversation_id}/messages")
def admin_messages(
    conversation_id: int, before: int | None = None, limit: int = Query(PAGE, ge=1, le=100),
    ctx: Context = Depends(request_context), conn: Connection = Depends(get_conn),
) -> dict:
    _require_admin(ctx)
    conv, _ = _load(conn, ctx, conversation_id, moderate=True)
    _audit(conn, ctx, "moderation.read", conversation_id)
    return {"conversation": _serialize(conn, ctx, [conv], with_unread=False)[0], **_message_page(conn, conversation_id, before, limit)}


# --- Real-time events -----------------------------------------------------------

@router.get("/events")
async def events(request: Request, enterprise: str) -> StreamingResponse:
    # Resolved with a short-lived connection so the stream doesn't hold a database connection open.
    with db.get_engine().begin() as conn:
        user = current_user(request, conn)
        ctx = request_context(request, user, conn)
    queue = broker.subscribe(ctx.user.id, ctx.enterprise_id)

    async def stream():
        try:
            yield "retry: 3000\n\n"
            while not await request.is_disconnected():
                try:
                    data = await asyncio.wait_for(queue.get(), timeout=15)
                    # A sign-out or expired session must also close an existing stream.
                    try:
                        with db.get_engine().begin() as conn:
                            account = current_user(request, conn)
                            request_context(request, account, conn)
                    except HTTPException:
                        break
                    yield f"data: {data}\n\n"
                except asyncio.TimeoutError:
                    yield ": keep-alive\n\n"
        finally:
            broker.unsubscribe(ctx.user.id, queue)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
