from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Annotated, Literal
from uuid import UUID

from cryptography.fernet import Fernet, InvalidToken
from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr
from sqlalchemy import func, select
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from novapryx.db import Settings, set_workspace, transaction
from novapryx.models import ProviderAttempt, ProviderCredential, ProviderVersion
from novapryx.providers.adapters import OllamaProvider, OpenAIProvider, transport
from novapryx.providers.contracts import Kind, ModelInfo, Provider, ProviderError, Usage

MODEL_TIMEOUT = 90
Rate = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=6)]


class ConfigureProvider(BaseModel):
    model_config = ConfigDict(extra="forbid")
    enabled: bool
    api_key: Annotated[SecretStr, Field(min_length=1, max_length=512)] | None = None
    input_usd_per_million: Rate | None = None
    output_usd_per_million: Rate | None = None


class ProviderState(BaseModel):
    provider: Kind
    status: Literal["Not configured", "Configured", "Disconnected", "Misconfigured"]
    version: int | None = None
    endpoint: str | None = None
    has_credential: bool = False
    input_usd_per_million: Rate | None = None
    output_usd_per_million: Rate | None = None


class Target(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: Kind
    model: Annotated[str, Field(min_length=1, max_length=180, pattern=r"^[\w.:-]+(?:/[\w.:-]+)*$")]


class StreamTest(Target):
    prompt: Annotated[str, Field(min_length=1, max_length=1200)]
    fallback: Target | None = None


class Trace(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    run_id: UUID
    provider: Kind
    config_version: int
    model: str
    model_revision: str | None
    status: str
    error_code: str | None
    started_at: datetime
    first_token_ms: int | None
    latency_ms: int | None
    input_tokens: int | None
    output_tokens: int | None
    estimated_cost_usd: Decimal | None


@dataclass(frozen=True)
class Connection:
    kind: Kind
    origin: str
    version: int
    secret: str | None = field(repr=False)
    input_rate: Decimal | None = None
    output_rate: Decimal | None = None


def vault(settings: Settings) -> Fernet:
    try:
        if settings.credential_key:
            return Fernet(settings.credential_key)
    except ValueError:
        pass
    raise HTTPException(503, "The server credential encryption key is unavailable.")


def current(db: Session, workspace_id: UUID, kind: Kind) -> ProviderVersion | None:
    return db.scalar(
        select(ProviderVersion)
        .where(ProviderVersion.workspace_id == workspace_id, ProviderVersion.provider == kind)
        .order_by(ProviderVersion.version.desc())
        .limit(1)
    )


def state(db: Session, workspace_id: UUID, kind: Kind, settings: Settings) -> ProviderState:
    revision = current(db, workspace_id, kind)
    endpoint = settings.ollama_origin if kind == "ollama" else "https://api.openai.com/v1/"
    has_credential = (
        kind == "openai" and db.get(ProviderCredential, (workspace_id, kind)) is not None
    )
    result = ProviderState(
        provider=kind, status="Not configured", endpoint=endpoint, has_credential=has_credential
    )
    if revision:
        result.version = revision.version
        result.input_usd_per_million = revision.input_usd_per_million
        result.output_usd_per_million = revision.output_usd_per_million
        if not revision.enabled:
            result.status = "Disconnected"
        elif endpoint and (kind == "ollama" or (has_credential and settings.credential_key)):
            result.status = "Configured"
        else:
            result.status = "Misconfigured"
    return result


def configure(
    db: Session, workspace_id: UUID, kind: Kind, data: ConfigureProvider, settings: Settings
) -> ProviderState:
    if data.api_key and (kind != "openai" or not data.enabled):
        raise HTTPException(422, "An API key is only accepted when OpenAI is enabled.")
    if data.enabled and kind == "ollama" and not settings.ollama_origin:
        raise HTTPException(409, "Set the local Ollama endpoint in the deployment configuration.")
    if kind == "ollama" and (
        data.input_usd_per_million is not None or data.output_usd_per_million is not None
    ):
        raise HTTPException(422, "Rates are available for hosted model calls.")
    revision = current(db, workspace_id, kind)
    if kind == "openai":
        secret = db.get(ProviderCredential, (workspace_id, kind))
        if not data.enabled and secret:
            db.delete(secret)
        if data.enabled and not secret and not data.api_key:
            raise HTTPException(422, "Enter an OpenAI API key.")
        if data.api_key:
            key = data.api_key.get_secret_value().strip()
            if not key or not key.isascii() or any(ch.isspace() for ch in key):
                raise HTTPException(422, "Enter a valid OpenAI API key.")
            ciphertext = vault(settings).encrypt(key.encode())
            if secret:
                secret.ciphertext = ciphertext
            else:
                db.add(
                    ProviderCredential(
                        workspace_id=workspace_id, provider=kind, ciphertext=ciphertext
                    )
                )
    db.add(
        ProviderVersion(
            workspace_id=workspace_id,
            provider=kind,
            version=(revision.version + 1) if revision else 1,
            enabled=data.enabled,
            input_usd_per_million=data.input_usd_per_million,
            output_usd_per_million=data.output_usd_per_million,
            created_at=datetime.now(UTC),
        )
    )
    db.flush()
    return state(db, workspace_id, kind, settings)


def connection(db: Session, workspace_id: UUID, kind: Kind, settings: Settings) -> Connection:
    revision = current(db, workspace_id, kind)
    if not revision or not revision.enabled:
        raise HTTPException(409, "Provider is not configured or is disconnected.")
    secret = settings.ollama_token if kind == "ollama" else None
    origin = settings.ollama_origin
    if kind == "openai":
        origin = "https://api.openai.com/v1/"
        record = db.get(ProviderCredential, (workspace_id, kind))
        if record is None:
            raise HTTPException(409, "OpenAI credentials are not configured.")
        try:
            secret = vault(settings).decrypt(record.ciphertext).decode()
        except InvalidToken:
            raise HTTPException(503, "The stored credential cannot be opened.") from None
    if not origin:
        raise HTTPException(409, "The local Ollama endpoint is not configured.")
    return Connection(
        kind,
        origin,
        revision.version,
        secret,
        revision.input_usd_per_million,
        revision.output_usd_per_million,
    )


@asynccontextmanager
async def open_provider(config: Connection) -> AsyncIterator[Provider]:
    async with transport(config.origin, config.secret) as client:
        yield (
            OllamaProvider(client, allow_stream=config.secret is None)
            if config.kind == "ollama"
            else OpenAIProvider(client)
        )


async def discover(config: Connection) -> list[ModelInfo]:
    try:
        async with open_provider(config) as adapter:
            return await adapter.models()
    except (KeyError, TypeError, ValueError):
        raise ProviderError("invalid_response", "Could not read the provider model list.") from None


def reserve(db: Session, workspace_id: UUID, run_id: UUID, config: Connection, model: str) -> UUID:
    now = datetime.now(UTC)
    recent = db.scalar(
        select(func.count())
        .select_from(ProviderAttempt)
        .where(
            ProviderAttempt.workspace_id == workspace_id,
            ProviderAttempt.started_at >= now - timedelta(minutes=1),
        )
    )
    active = db.scalar(
        select(ProviderAttempt.id)
        .where(
            ProviderAttempt.workspace_id == workspace_id,
            ProviderAttempt.status == "running",
            ProviderAttempt.started_at >= now - timedelta(seconds=MODEL_TIMEOUT + 15),
        )
        .limit(1)
    )
    if active or (recent is not None and recent >= 6):
        raise HTTPException(429, "A provider check is active or the workspace limit was reached.")
    return start_attempt(db, workspace_id, run_id, config, model)


def start_attempt(
    db: Session, workspace_id: UUID, run_id: UUID, config: Connection, model: str
) -> UUID:
    row = ProviderAttempt(
        workspace_id=workspace_id,
        provider=config.kind,
        config_version=config.version,
        run_id=run_id,
        model=model,
        status="running",
        started_at=datetime.now(UTC),
    )
    db.add(row)
    db.flush()
    return row.id


def estimate(config: Connection, usage: Usage) -> Decimal | None:
    if (
        config.input_rate is None
        or config.output_rate is None
        or usage.input_tokens is None
        or usage.output_tokens is None
    ):
        return None
    return (
        (config.input_rate * usage.input_tokens + config.output_rate * usage.output_tokens)
        / 1_000_000
    ).quantize(Decimal("0.000000001"))


def finish_attempt(
    engine: Engine, workspace_id: UUID, attempt_id: UUID, trace: dict[str, object]
) -> Trace:
    with transaction(engine) as db:
        set_workspace(db, workspace_id)
        row = db.get(ProviderAttempt, attempt_id)
        if row is None:
            raise RuntimeError("Provider attempt disappeared.")
        for key, value in trace.items():
            setattr(row, key, value)
        db.flush()
        return Trace.model_validate(row)
