from collections.abc import AsyncIterator, Iterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from secrets import token_urlsafe
from typing import Annotated, cast
from uuid import UUID

from fastapi import Depends, FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.middleware.base import RequestResponseEndpoint

from novapryx.db import (
    Settings,
    api_engine,
    set_identity,
    set_invitation,
    set_workspace,
    transaction,
)
from novapryx.identity import (
    SESSION_AGE,
    check_auth_rate,
    create_workspace,
    csrf_token,
    digest,
    guard_last_admin,
    issue_session,
    lock_workspace,
    new_password_hash,
    normalize_email,
    tokens_match,
    verify_login,
    verify_password,
    workspace_access,
)
from novapryx.models import BrowserSession, Invitation, Membership, Role, User
from novapryx.schemas import (
    AcceptInvitation,
    CreateInvitation,
    CreateWorkspace,
    IssuedInvitation,
    Login,
    Member,
    SessionView,
    UpdateRole,
    WorkspaceAccess,
)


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


def session_view(db: Session, user: User, token: str) -> SessionView:
    set_identity(db, user.id)
    return SessionView(
        id=user.id,
        email=user.email,
        csrf_token=csrf_token(token),
        workspaces=workspace_access(db, user.id),
    )


def workspace_scope(db: Session, workspace_id: UUID, actor_id: UUID, write: bool = False) -> None:
    role_query = select(Membership.role).where(
        Membership.workspace_id == workspace_id, Membership.user_id == actor_id
    )
    role = db.scalar(role_query)
    if role is None:
        raise HTTPException(404, "Workspace not found.")
    if write and role != Role.ADMIN:
        raise HTTPException(403, "An Admin role is required.")
    set_workspace(db, workspace_id)
    if write:
        lock_workspace(db, workspace_id)
        if db.scalar(role_query) != Role.ADMIN:
            raise HTTPException(403, "An Admin role is required.")


def build_app(engine: Engine | None = None, settings: Settings | None = None) -> FastAPI:
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.engine = engine or api_engine()
        app.state.settings = settings or Settings.load()
        try:
            yield
        finally:
            if engine is None:
                app.state.engine.dispose()

    app = FastAPI(title="NovaPryx API", version="1.0.0", lifespan=lifespan)

    @app.middleware("http")
    async def response_headers(request: Request, call_next: RequestResponseEndpoint) -> Response:
        response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, _error: RequestValidationError) -> JSONResponse:
        # FastAPI's default validation details can include submitted secrets.
        return JSONResponse(status_code=422, content={"detail": "Check the request fields."})

    @app.get("/health/live")
    def live() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/health/ready")
    def ready(request: Request) -> dict[str, str]:
        try:
            with transaction(engine_for(request)) as db:
                db.execute(select(User.id).limit(0))
        except SQLAlchemyError:
            raise HTTPException(503, "Database unavailable.") from None
        return {"status": "ready"}

    @app.get("/api/v1/auth/csrf")
    def pre_login_csrf(request: Request, response: Response) -> dict[str, str]:
        token = request.cookies.get(cookie_name(request, "login")) or token_urlsafe(32)
        set_cookie(request, response, "login", token, 600)
        return {"csrf_token": token}

    @app.post("/api/v1/auth/login")
    def login(data: Login, request: Request, response: Response, db: Db) -> SessionView:
        login_csrf(request)
        email = normalize_email(data.email)
        peer = request.client.host if request.client else "unknown"
        check_auth_rate(engine_for(request), email, peer)
        user = verify_login(db, email, data.password.get_secret_value())
        token = issue_session(db, user.id, request.cookies.get(cookie_name(request, "session")))
        set_cookie(request, response, "session", token, int(SESSION_AGE.total_seconds()))
        return session_view(db, user, token)

    @app.get("/api/v1/auth/session")
    def get_session(db: Db, auth: Auth) -> SessionView:
        user, _, token = auth
        return session_view(db, user, token)

    @app.post("/api/v1/auth/logout", status_code=204)
    def logout(request: Request, response: Response, db: Db, auth: Auth) -> None:
        _, session, _ = auth
        db.delete(session)
        response.delete_cookie(
            cookie_name(request, "session"),
            path="/",
            secure=settings_for(request).secure_cookies,
            httponly=True,
            samesite="lax",
        )

    @app.get("/api/v1/workspaces")
    def workspaces(db: Db, auth: Auth) -> list[WorkspaceAccess]:
        return workspace_access(db, auth[0].id)

    @app.post("/api/v1/workspaces", status_code=201)
    def add_workspace(data: CreateWorkspace, db: Db, auth: Auth) -> WorkspaceAccess:
        return create_workspace(db, data.name, auth[0].id)

    @app.get("/api/v1/workspaces/{workspace_id}/members")
    def members(workspace_id: UUID, db: Db, auth: Auth, after: UUID | None = None) -> list[Member]:
        workspace_scope(db, workspace_id, auth[0].id)
        query = (
            select(User.id, User.email, Membership.role)
            .join(Membership, Membership.user_id == User.id)
            .where(Membership.workspace_id == workspace_id)
            .order_by(User.id)
            .limit(100)
        )
        if after:
            query = query.where(User.id > after)
        return [Member(id=row.id, email=row.email, role=row.role) for row in db.execute(query)]

    @app.post("/api/v1/workspaces/{workspace_id}/invitations", status_code=201)
    def invite(workspace_id: UUID, data: CreateInvitation, db: Db, auth: Auth) -> IssuedInvitation:
        workspace_scope(db, workspace_id, auth[0].id, write=True)
        email = normalize_email(data.email)
        exists = db.scalar(
            select(Membership.user_id)
            .join(User, User.id == Membership.user_id)
            .where(Membership.workspace_id == workspace_id, User.email == email)
        )
        if exists:
            raise HTTPException(409, "That person already belongs to this workspace.")
        now = datetime.now(UTC)
        db.execute(
            update(Invitation)
            .where(
                Invitation.workspace_id == workspace_id,
                Invitation.email == email,
                Invitation.used_at.is_(None),
            )
            .values(used_at=now)
        )
        token = token_urlsafe(32)
        expires_at = now + timedelta(days=2)
        db.add(
            Invitation(
                workspace_id=workspace_id,
                email=email,
                role=data.role,
                digest=digest(token),
                expires_at=expires_at,
            )
        )
        db.flush()
        return IssuedInvitation(token=token, expires_at=expires_at)

    @app.post("/api/v1/auth/accept-invitation")
    def accept_invitation(
        data: AcceptInvitation, request: Request, response: Response, db: Db
    ) -> SessionView:
        login_csrf(request)
        token_digest = digest(data.token.get_secret_value())
        peer = request.client.host if request.client else "unknown"
        check_auth_rate(engine_for(request), token_digest, peer)
        set_invitation(db, token_digest)
        query = select(Invitation).where(
            Invitation.digest == token_digest,
            Invitation.used_at.is_(None),
            Invitation.expires_at > datetime.now(UTC),
        )
        workspace_id = db.scalar(query.with_only_columns(Invitation.workspace_id))
        if workspace_id is None:
            raise HTTPException(404, "Invitation is invalid, expired or already used.")
        set_workspace(db, workspace_id)
        lock_workspace(db, workspace_id)
        invitation = db.scalar(query)
        if invitation is None or invitation.expires_at <= datetime.now(UTC):
            raise HTTPException(404, "Invitation is invalid, expired or already used.")
        password = data.password.get_secret_value()
        user = db.scalar(select(User).where(User.email == invitation.email))
        if user is None:
            db.execute(
                insert(User)
                .values(email=invitation.email, password_hash=new_password_hash(password))
                .on_conflict_do_nothing(index_elements=[User.email])
            )
            user = db.scalars(select(User).where(User.email == invitation.email)).one()
        if not verify_password(user.password_hash, password):
            raise HTTPException(401, "Enter your existing account password.")
        if db.get(Membership, (workspace_id, user.id)):
            raise HTTPException(409, "You already belong to this workspace.")
        db.add(Membership(workspace_id=workspace_id, user_id=user.id, role=invitation.role))
        invitation.used_at = datetime.now(UTC)
        token = issue_session(db, user.id, request.cookies.get(cookie_name(request, "session")))
        db.flush()
        set_workspace(db, None)
        set_cookie(request, response, "session", token, int(SESSION_AGE.total_seconds()))
        return session_view(db, user, token)

    @app.patch("/api/v1/workspaces/{workspace_id}/members/{user_id}")
    def update_member(
        workspace_id: UUID, user_id: UUID, data: UpdateRole, db: Db, auth: Auth
    ) -> Member:
        workspace_scope(db, workspace_id, auth[0].id, write=True)
        member = db.get(Membership, (workspace_id, user_id))
        if member is None:
            raise HTTPException(404, "Member not found.")
        guard_last_admin(db, member, data.role)
        member.role = data.role
        email = db.scalars(select(User.email).where(User.id == user_id)).one()
        return Member(id=user_id, email=email, role=member.role)

    @app.delete("/api/v1/workspaces/{workspace_id}/members/{user_id}", status_code=204)
    def remove_member(workspace_id: UUID, user_id: UUID, db: Db, auth: Auth) -> None:
        workspace_scope(db, workspace_id, auth[0].id, write=True)
        member = db.get(Membership, (workspace_id, user_id))
        if member is None:
            raise HTTPException(404, "Member not found.")
        guard_last_admin(db, member, None)
        db.delete(member)

    return app


app = build_app()
