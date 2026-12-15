"""Session and messaging tables. Toast uses a separate, read-only connection."""
from datetime import datetime, timezone
import os
from pathlib import Path

from sqlalchemy import (
    Boolean, Column, DateTime, ForeignKey, Index, Integer, MetaData, String, Table, Unicode, UnicodeText,
    create_engine, event,
)
from sqlalchemy.engine import Engine

ROOT = Path(__file__).resolve().parents[1]
metadata = MetaData()

enterprises = Table(
    "enterprises", metadata,
    Column("id", String(32), primary_key=True),
    Column("name", Unicode(100), nullable=False),
)

locations = Table(
    "locations", metadata,
    Column("id", String(32), primary_key=True),
    Column("enterprise_id", String(32), ForeignKey("enterprises.id"), nullable=False, index=True),
    Column("name", Unicode(100), nullable=False),
    Column("store_number", Integer, nullable=False),
    Column("district", Unicode(100), nullable=False),
)

users = Table(
    "users", metadata,
    Column("id", String(64), primary_key=True),
    # Home enterprise: where the account lands after signing in.
    Column("enterprise_id", String(32), ForeignKey("enterprises.id"), nullable=False),
    Column("name", Unicode(120), nullable=False),
    Column("email", Unicode(254), nullable=False, unique=True),
    Column("role", String(32), nullable=False),
    Column("active", Boolean, nullable=False, default=True),
    # Operational employee record (schedules, labor) for crew accounts.
    Column("employee_id", String(64), nullable=True),
    Column("password_hash", String(255), nullable=False),
)

# Enterprises an account may work in. Most accounts have one; administrators can have several.
user_enterprises = Table(
    "user_enterprises", metadata,
    Column("user_id", String(64), ForeignKey("users.id"), primary_key=True),
    Column("enterprise_id", String(32), ForeignKey("enterprises.id"), primary_key=True),
)

# Store assignments: where crew work, which stores a manager runs, which stores a district manager covers.
user_locations = Table(
    "user_locations", metadata,
    Column("user_id", String(64), ForeignKey("users.id"), primary_key=True),
    Column("location_id", String(32), ForeignKey("locations.id"), primary_key=True),
    Index("ix_user_locations_location", "location_id"),
)

sessions = Table(
    "sessions", metadata,
    # SHA-256 of the cookie token, so a database leak doesn't expose usable sessions.
    Column("token_hash", String(64), primary_key=True),
    Column("user_id", String(64), ForeignKey("users.id"), nullable=False, index=True),
    Column("created_at", DateTime, nullable=False),
    Column("expires_at", DateTime, nullable=False),
)

conversations = Table(
    "conversations", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("enterprise_id", String(32), ForeignKey("enterprises.id"), nullable=False),
    Column("kind", String(16), nullable=False),  # 'direct' | 'group'
    Column("title", Unicode(120), nullable=True),
    # Direct chats: "direct:<enterprise>:<userA>|<userB>" so each pair has one conversation.
    # Groups: "group:<random>". Never NULL, because SQL Server unique constraints allow one NULL only.
    Column("pair_key", String(200), nullable=False, unique=True),
    Column("created_by", String(64), ForeignKey("users.id"), nullable=False),
    Column("created_at", DateTime, nullable=False),
    Column("last_message_at", DateTime, nullable=False),
    Index("ix_conversations_enterprise_activity", "enterprise_id", "last_message_at"),
)

conversation_members = Table(
    "conversation_members", metadata,
    Column("conversation_id", Integer, ForeignKey("conversations.id"), primary_key=True),
    Column("user_id", String(64), ForeignKey("users.id"), primary_key=True),
    Column("added_by", String(64), ForeignKey("users.id"), nullable=False),
    Column("joined_at", DateTime, nullable=False),
    # Highest message id this member has read; drives unread counts and read receipts.
    Column("last_read_message_id", Integer, nullable=False, default=0),
    Index("ix_conversation_members_user", "user_id"),
)

messages = Table(
    "messages", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("conversation_id", Integer, ForeignKey("conversations.id"), nullable=False),
    Column("sender_id", String(64), ForeignKey("users.id"), nullable=False),
    Column("body", UnicodeText, nullable=False),
    Column("reply_to_id", Integer, nullable=True),
    Column("created_at", DateTime, nullable=False),
    Column("edited_at", DateTime, nullable=True),
    Column("deleted_at", DateTime, nullable=True),
    Index("ix_messages_conversation", "conversation_id", "id"),
)

notifications = Table(
    "notifications", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("user_id", String(64), ForeignKey("users.id"), nullable=False),
    Column("enterprise_id", String(32), ForeignKey("enterprises.id"), nullable=False),
    Column("kind", String(32), nullable=False),  # 'message' | 'added_to_group'
    Column("conversation_id", Integer, ForeignKey("conversations.id"), nullable=False),
    Column("message_id", Integer, nullable=True),
    Column("actor_id", String(64), ForeignKey("users.id"), nullable=False),
    Column("created_at", DateTime, nullable=False),
    Column("read_at", DateTime, nullable=True),
    Index("ix_notifications_user", "user_id", "enterprise_id", "read_at"),
)

# Administrator access to conversations they are not part of.
audit_log = Table(
    "audit_log", metadata,
    Column("id", Integer, primary_key=True, autoincrement=True),
    Column("actor_id", String(64), ForeignKey("users.id"), nullable=False),
    Column("enterprise_id", String(32), ForeignKey("enterprises.id"), nullable=False),
    Column("action", String(64), nullable=False),
    Column("conversation_id", Integer, nullable=True),
    Column("detail", Unicode(400), nullable=True),
    Column("created_at", DateTime, nullable=False),
    Index("ix_audit_log_enterprise", "enterprise_id", "created_at"),
)


def utcnow() -> datetime:
    """Naive UTC timestamp; every stored time is UTC."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def iso(value: datetime | None) -> str | None:
    return None if value is None else value.isoformat(timespec="seconds") + "Z"


DEMO_DB = ROOT / "data" / "class-demo.db"
PRIVATE_ROOT = Path.home() / ".pita-way"


def is_demo() -> bool:
    mode = os.environ.get("PITA_MODE", "demo")
    if mode not in {"demo", "private"}:
        raise RuntimeError("Choose demo or private for PITA_MODE.")
    return mode == "demo"


def database_url() -> str:
    url = os.environ.get("DATABASE_URL")
    if is_demo():
        if url:
            raise RuntimeError("Unset DATABASE_URL for the isolated demo.")
        path = DEMO_DB
    elif url:
        return url
    else:
        path = PRIVATE_ROOT / "manager.db"
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    return f"sqlite:///{path.as_posix()}"


def make_engine(url: str | None = None) -> Engine:
    url = url or database_url()
    engine = create_engine(url, pool_pre_ping=True, hide_parameters=True)
    if engine.dialect.name == "sqlite":
        @event.listens_for(engine, "connect")
        def _sqlite_pragmas(connection, _record):
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.close()
    return engine


_engine: Engine | None = None


def get_engine() -> Engine:
    global _engine
    if _engine is None:
        _engine = make_engine()
    return _engine


def set_engine(engine: Engine) -> None:
    """Tests point the app at their own database."""
    global _engine
    _engine = engine
