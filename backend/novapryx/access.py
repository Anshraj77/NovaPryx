from collections.abc import Iterator
from datetime import UTC, datetime
from typing import Annotated, cast
from uuid import UUID

from fastapi import Depends, HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from novapryx.db import Settings, set_identity, set_workspace, transaction
from novapryx.identity import csrf_token, digest, lock_workspace, tokens_match
from novapryx.models import BrowserSession, Membership, Role, User


def engine_for(request: Request) -> Engine:
    return cast(Engine, request.app.state.engine)


def settings_for(request: Request) -> Settings:
    return cast(Settings, request.app.state.settings)


def database(request: Request) -> Iterator[Session]:
    with transaction(engine_for(request)) as db:
        yield db


Db = Annotated[Session, Depends(database, scope="function")]


def cookie_name(request: Request, name: str) -> str:
    prefix = "__Host-" if settings_for(request).secure_cookies else ""
    return f"{prefix}novapryx_{name}"


def set_cookie(request: Request, response: Response, name: str, token: str, seconds: int) -> None:
    response.set_cookie(
        cookie_name(request, name),
        token,
        max_age=seconds,
        path="/",
        httponly=True,
        secure=settings_for(request).secure_cookies,
        samesite="lax",
    )


def check_csrf(request: Request, expected: str | None) -> None:
    actual = request.headers.get("X-CSRF-Token")
    if (
        request.headers.get("Origin") != settings_for(request).origin
        or not actual
        or not expected
        or not tokens_match(actual, expected)
    ):
        raise HTTPException(403, "Request verification failed.")


def login_csrf(request: Request) -> None:
    check_csrf(request, request.cookies.get(cookie_name(request, "login")))


def authenticated(request: Request, db: Db) -> tuple[User, BrowserSession, str]:
    token = request.cookies.get(cookie_name(request, "session"))
    if not token:
        raise HTTPException(401, "Sign in to continue.")
    row = db.execute(
        select(User, BrowserSession)
        .join(BrowserSession, BrowserSession.user_id == User.id)
        .where(
            BrowserSession.digest == digest(token),
            BrowserSession.expires_at > datetime.now(UTC),
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(401, "Sign in to continue.")
    user, session = row
    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        check_csrf(request, csrf_token(token))
    set_identity(db, user.id)
    return user, session, token


Auth = Annotated[tuple[User, BrowserSession, str], Depends(authenticated)]


def workspace_scope(
    db: Session,
    workspace_id: UUID,
    actor_id: UUID,
    write: bool = False,
    *,
    admin: bool = False,
) -> Role:
    role_query = select(Membership.role).where(
        Membership.workspace_id == workspace_id, Membership.user_id == actor_id
    )
    role = db.scalar(role_query)
    if role is None:
        raise HTTPException(404, "Workspace not found.")
    if (write or admin) and role != Role.ADMIN:
        raise HTTPException(403, "An Admin role is required.")
    set_workspace(db, workspace_id)
    if write:
        lock_workspace(db, workspace_id)
        if db.scalar(role_query) != Role.ADMIN:
            raise HTTPException(403, "An Admin role is required.")
    return role
