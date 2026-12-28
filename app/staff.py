"""Staff accounts: passwords and sessions."""

import hashlib
import secrets
from base64 import b64decode, b64encode
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.orm import Session

from app.models import Staff, StaffSession

SESSION_LENGTH = timedelta(hours=8)
MIN_PASSWORD, MAX_PASSWORD = 12, 128

# OWASP's recommended strength for scrypt: 32 MB of memory for each guess.
COST = {"n": 2**15, "r": 8, "p": 3}
MEMORY = 64 * 1024 * 1024


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    key = hashlib.scrypt(password.encode(), salt=salt, maxmem=MEMORY, **COST)
    return "$".join(["scrypt", *map(str, COST.values()), b64(salt), b64(key)])


def check_password(password: str, saved: str | None) -> bool:
    """Without a saved hash, the same work is done, so timing does not reveal who exists."""
    _, n, r, p, salt, key = (saved or NOBODY).split("$")
    given = hashlib.scrypt(
        password.encode(), salt=b64decode(salt), n=int(n), r=int(r), p=int(p), maxmem=MEMORY
    )
    return secrets.compare_digest(given, b64decode(key)) and saved is not None


def b64(value: bytes) -> str:
    return b64encode(value).decode()


NOBODY = "$".join(["scrypt", *map(str, COST.values()), b64(b"0" * 16), b64(b"0" * 64)])


def start_session(db: Session, staff: Staff) -> str:
    """Returns the token for the cookie. Only its hash is saved, so a copied database is no use."""
    now = datetime.now(UTC)
    db.execute(delete(StaffSession).where(StaffSession.expires_at < now))
    token = secrets.token_urlsafe(32)
    db.add(
        StaffSession(
            token_hash=token_hash(token), staff_id=staff.id, expires_at=now + SESSION_LENGTH
        )
    )
    return token


def staff_for(db: Session, token: str) -> Staff | None:
    """Read on every request, so disabling someone works at once."""
    return db.scalar(
        select(Staff)
        .join(StaffSession, StaffSession.staff_id == Staff.id)
        .where(
            StaffSession.token_hash == token_hash(token),
            StaffSession.expires_at > datetime.now(UTC),
            Staff.active,
        )
    )


def end_session(db: Session, token: str) -> None:
    db.execute(delete(StaffSession).where(StaffSession.token_hash == token_hash(token)))


def end_all_sessions(db: Session, staff: Staff) -> None:
    db.execute(delete(StaffSession).where(StaffSession.staff_id == staff.id))


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()
