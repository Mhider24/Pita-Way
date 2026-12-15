"""One local account for an authorized private review. No sample users or remote writes."""
from getpass import getpass
import os

from sqlalchemy import insert, select

from backend import db
from backend.passwords import hash_password


def provision(email: str, password: str) -> None:
    if db.is_demo() or os.environ.get("DATABASE_URL"):
        raise ValueError("Set PITA_MODE=private and unset DATABASE_URL. Only local setup is supported.")
    if "@" not in email or email.lower().endswith(".example") or len(password) < 16:
        raise ValueError("Use a non-demo email and at least 16 password characters.")
    engine = db.get_engine()
    if engine.dialect.name != "sqlite" or engine.url.database != (db.PRIVATE_ROOT / "manager.db").as_posix():
        raise ValueError("Expected the isolated local manager database.")
    db.metadata.create_all(engine)
    with engine.begin() as conn:
        if conn.execute(select(db.enterprises)).first():
            raise ValueError("An account database already exists. Nothing changed.")
        conn.execute(insert(db.enterprises).values(id="pw", name="Pita Way"))
        conn.execute(insert(db.locations).values(id="pw-101", enterprise_id="pw", name="Clarkston",
                                                 store_number=101, district="Michigan"))
        conn.execute(insert(db.users).values(id="private-manager", enterprise_id="pw", name="Store manager",
                                             email=email, role="store_manager", active=True,
                                             password_hash=hash_password(password)))
        conn.execute(insert(db.user_enterprises).values(user_id="private-manager", enterprise_id="pw"))
        conn.execute(insert(db.user_locations).values(user_id="private-manager", location_id="pw-101"))


if __name__ == "__main__":
    try:
        provision(input("Approved manager email: ").strip().lower(), getpass("New local password: "))
    except ValueError as error:
        raise SystemExit(str(error))
    print("Local manager created.")
