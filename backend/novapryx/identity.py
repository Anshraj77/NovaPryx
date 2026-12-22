from datetime import UTC, datetime, timedelta
from hashlib import sha256
from hmac import compare_digest
from hmac import digest as hmac_digest
from secrets import token_urlsafe
from uuid import UUID, uuid4

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError
from fastapi import HTTPException
from sqlalchemy import case, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from novapryx.db import set_workspace, transaction
from novapryx.models import BrowserSession, Membership, RateBucket, Role, User, Workspace
from novapryx.schemas import WorkspaceAccess

PASSWORD_MIN_LENGTH = 12
SESSION_AGE = timedelta(hours=12)
LOGIN_WINDOW = timedelta(minutes=5)
PASSWORDS = PasswordHasher()
DUMMY_HASH = PASSWORDS.hash(token_urlsafe(32))


def normalize_email(email: str) -> str:
    return email.lower()


def digest(secret: str) -> str:
    return sha256(secret.encode()).hexdigest()


def csrf_token(session_token: str) -> str:
    return hmac_digest(session_token.encode(), b"novapryx:csrf:v1", "sha256").hex()


def tokens_match(actual: str, expected: str) -> bool:
    return compare_digest(actual.encode(), expected.encode())


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return PASSWORDS.verify(password_hash, password)
    except (VerificationError, InvalidHashError):
        return False


def new_password_hash(password: str) -> str:
    if not PASSWORD_MIN_LENGTH <= len(password) <= 256:
        raise HTTPException(422, "New passwords must be between 12 and 256 characters.")
    return PASSWORDS.hash(password)


def check_auth_rate(engine: Engine, identity: str, peer: str) -> None:
    now = datetime.now(UTC)
    oldest = now - LOGIN_WINDOW
    allowed = []
    with transaction(engine) as db:
        # Separate transaction keeps failed authentication attempts counted.
        for scope, value, maximum in (("peer", peer, 60), ("account", identity, 10)):
            stmt = insert(RateBucket).values(
                key=f"{scope}:{digest(value)}", window_start=now, attempts=1
            )
            expired = RateBucket.window_start <= oldest
            returning = stmt.on_conflict_do_update(
                index_elements=[RateBucket.key],
                set_={
                    "window_start": case((expired, now), else_=RateBucket.window_start),
                    "attempts": case((expired, 1), else_=RateBucket.attempts + 1),
                },
            ).returning(RateBucket.attempts)
            attempts = db.scalar(returning)
            allowed.append(attempts is not None and attempts <= maximum)
        if all(allowed):
            db.execute(delete(RateBucket).where(RateBucket.window_start < now - timedelta(days=1)))
    if not all(allowed):
        raise HTTPException(
            429, "Too many attempts. Try again in five minutes.", headers={"Retry-After": "300"}
        )


def verify_login(db: Session, email: str, password: str) -> User:
    user = db.scalar(select(User).where(User.email == email))
    current_hash = user.password_hash if user else DUMMY_HASH
    if not verify_password(current_hash, password) or user is None:
        raise HTTPException(401, "Email or password is incorrect.")
    if PASSWORDS.check_needs_rehash(current_hash):
        user.password_hash = PASSWORDS.hash(password)
    return user


def issue_session(db: Session, user_id: UUID, old_token: str | None) -> str:
    now = datetime.now(UTC)
    if old_token:
        db.execute(delete(BrowserSession).where(BrowserSession.digest == digest(old_token)))
    db.execute(
        delete(BrowserSession).where(
            BrowserSession.user_id == user_id, BrowserSession.expires_at <= now
        )
    )
    token = token_urlsafe(32)
    db.add(BrowserSession(digest=digest(token), user_id=user_id, expires_at=now + SESSION_AGE))
    return token


def workspace_access(db: Session, user_id: UUID) -> list[WorkspaceAccess]:
    rows = db.execute(
        select(Workspace.id, Workspace.name, Membership.role)
        .join(Membership, Membership.workspace_id == Workspace.id)
        .where(Membership.user_id == user_id)
        .order_by(Workspace.name, Workspace.id)
    )
    return [WorkspaceAccess(id=row.id, name=row.name, role=row.role) for row in rows]


def create_workspace(db: Session, name: str, user_id: UUID) -> WorkspaceAccess:
    workspace_id = uuid4()
    set_workspace(db, workspace_id)
    db.add(Workspace(id=workspace_id, name=name))
    db.flush()
    db.add(Membership(workspace_id=workspace_id, user_id=user_id, role=Role.ADMIN))
    db.flush()
    return WorkspaceAccess(id=workspace_id, name=name, role=Role.ADMIN)


def lock_workspace(db: Session, workspace_id: UUID) -> None:
    if (
        db.scalar(select(Workspace.id).where(Workspace.id == workspace_id).with_for_update())
        is None
    ):
        raise HTTPException(404, "Workspace not found.")


def guard_last_admin(db: Session, member: Membership, new_role: Role | None) -> None:
    if member.role == Role.ADMIN and new_role != Role.ADMIN:
        admins = db.scalar(
            select(func.count())
            .select_from(Membership)
            .where(Membership.workspace_id == member.workspace_id, Membership.role == Role.ADMIN)
        )
        if admins == 1:
            raise HTTPException(409, "A workspace must have at least one Admin.")
