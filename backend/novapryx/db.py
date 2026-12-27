from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass, field
from os import environ
from typing import Literal, Self
from urllib.parse import urlsplit
from uuid import UUID

from sqlalchemy import URL, create_engine, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session


def database_url(role: Literal["api", "migrator"]) -> URL:
    tls_options = {}
    if sslmode := environ.get("NOVAPRYX_DB_SSLMODE"):
        tls_options["sslmode"] = sslmode
    if sslrootcert := environ.get("NOVAPRYX_DB_SSLROOTCERT"):
        tls_options["sslrootcert"] = sslrootcert
    return URL.create(
        "postgresql+psycopg",
        username=f"novapryx_{role}",
        password=environ[f"NOVAPRYX_{role.upper()}_PASSWORD"],
        host=environ.get("NOVAPRYX_DB_HOST", "127.0.0.1"),
        port=int(environ.get("NOVAPRYX_DB_PORT", "55432")),
        database=environ.get("NOVAPRYX_DB_NAME", "novapryx"),
        query=tls_options,
    )


@dataclass(frozen=True)
class Settings:
    origin: str
    secure_cookies: bool = True
    ollama_origin: str | None = None
    credential_key: str | None = field(default=None, repr=False)
    ollama_token: str | None = field(default=None, repr=False)

    @classmethod
    def load(cls) -> Self:
        origin = environ.get("NOVAPRYX_ORIGIN", "https://localhost:3000")
        insecure = environ.get("NOVAPRYX_LOCAL_HTTP") == "1"
        url = urlsplit(origin)
        if not url.hostname or url.username or url.path or url.query or url.fragment:
            raise ValueError("NOVAPRYX_ORIGIN must be a browser origin")
        if insecure and (url.scheme != "http" or url.hostname not in {"localhost", "127.0.0.1"}):
            raise ValueError("Local HTTP cookies require a loopback browser origin")
        if not insecure and url.scheme != "https":
            raise ValueError("Secure deployments require an HTTPS origin")
        ollama = environ.get("NOVAPRYX_OLLAMA_ORIGIN") or None
        ollama_token = environ.get("NOVAPRYX_HOSTED_OLLAMA_TOKEN") or None
        if ollama and ollama not in {"http://127.0.0.1:11434", "http://host.docker.internal:11434"}:
            endpoint = urlsplit(ollama)
            if (
                endpoint.scheme != "https"
                or not endpoint.hostname
                or not endpoint.hostname.endswith(".onrender.com")
                or ollama != f"https://{endpoint.hostname}"
                or not ollama_token
                or len(ollama_token) < 32
            ):
                raise ValueError("Use an approved local endpoint or an authenticated Render origin")
        else:
            ollama_token = None
        return cls(
            origin=origin,
            secure_cookies=not insecure,
            ollama_origin=ollama,
            credential_key=environ.get("NOVAPRYX_CREDENTIAL_KEY") or None,
            ollama_token=ollama_token,
        )


def api_engine() -> Engine:
    return create_engine(database_url("api"), pool_pre_ping=True, hide_parameters=True)


@contextmanager
def transaction(engine: Engine) -> Iterator[Session]:
    with Session(engine, expire_on_commit=False) as db, db.begin():
        yield db


def set_identity(db: Session, user_id: UUID) -> None:
    db.execute(text("SELECT set_config('novapryx.user_id', :value, true)"), {"value": str(user_id)})


def set_workspace(db: Session, workspace_id: UUID | None) -> None:
    db.execute(
        text("SELECT set_config('novapryx.workspace_id', :value, true)"),
        {"value": str(workspace_id) if workspace_id is not None else ""},
    )


def set_invitation(db: Session, digest: str) -> None:
    db.execute(text("SELECT set_config('novapryx.invitation', :value, true)"), {"value": digest})
