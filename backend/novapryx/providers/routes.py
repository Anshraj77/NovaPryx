import asyncio
import json
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from time import monotonic
from uuid import UUID, uuid4

import anyio
from fastapi import APIRouter, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.engine import Engine

from novapryx.access import Auth, Db, engine_for, settings_for, workspace_scope
from novapryx.db import set_workspace, transaction
from novapryx.models import ProviderAttempt
from novapryx.providers.contracts import (
    ChatRequest,
    Kind,
    Message,
    ModelInfo,
    ProviderError,
    Usage,
    require,
)
from novapryx.providers.service import (
    MODEL_TIMEOUT,
    ConfigureProvider,
    Connection,
    ProviderState,
    StreamTest,
    Trace,
    configure,
    connection,
    discover,
    estimate,
    finish_attempt,
    open_provider,
    reserve,
    start_attempt,
    state,
)

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}", tags=["providers"])


class ConnectionCheck(BaseModel):
    status: str
    message: str
    model_count: int | None = None
    models: list[ModelInfo] | None = None


@router.get("/providers/{kind}")
def read_provider(
    workspace_id: UUID, kind: Kind, request: Request, db: Db, auth: Auth
) -> ProviderState:
    workspace_scope(db, workspace_id, auth[0].id)
    return state(db, workspace_id, kind, settings_for(request))


@router.put("/providers/{kind}")
def put_provider(
    workspace_id: UUID, kind: Kind, payload: ConfigureProvider, request: Request, db: Db, auth: Auth
) -> ProviderState:
    workspace_scope(db, workspace_id, auth[0].id, write=True)
    return configure(db, workspace_id, kind, payload, settings_for(request))


async def list_models(config: Connection) -> list[ModelInfo]:
    try:
        async with asyncio.timeout(15):
            return await discover(config)
    except TimeoutError:
        raise ProviderError(
            "timeout", "The provider did not respond in time.", retryable=True
        ) from None


@router.get("/providers/{kind}/models")
def models(workspace_id: UUID, kind: Kind, request: Request, db: Db, auth: Auth) -> list[ModelInfo]:
    workspace_scope(db, workspace_id, auth[0].id, admin=True)
    config = connection(db, workspace_id, kind, settings_for(request))
    db.commit()
    try:
        return anyio.from_thread.run(list_models, config)
    except ProviderError as exc:
        raise HTTPException(502, str(exc)) from None


@router.post("/providers/{kind}/test")
def test_connection(
    workspace_id: UUID, kind: Kind, request: Request, db: Db, auth: Auth
) -> ConnectionCheck:
    workspace_scope(db, workspace_id, auth[0].id, admin=True)
    config = connection(db, workspace_id, kind, settings_for(request))
    db.commit()
    try:
        entries = anyio.from_thread.run(list_models, config)
    except ProviderError as exc:
        return ConnectionCheck(
            status="Misconfigured" if exc.code == "authentication" else "Unavailable",
            message=str(exc),
        )
    return ConnectionCheck(
        status="Connected",
        message="Provider answered the model list request.",
        model_count=len(entries),
        models=entries,
    )


def event(name: str, data: dict[str, object]) -> str:
    return f"event: {name}\ndata: {json.dumps(data)}\n\n"


@dataclass(frozen=True)
class PlannedAttempt:
    connection: Connection
    model: str


def add_fallback(engine: Engine, workspace_id: UUID, run_id: UUID, plan: PlannedAttempt) -> UUID:
    with transaction(engine) as db:
        set_workspace(db, workspace_id)
        return start_attempt(db, workspace_id, run_id, plan.connection, plan.model)


async def stream_test(
    engine: Engine,
    workspace_id: UUID,
    run_id: UUID,
    first_id: UUID,
    prompt: str,
    plans: list[PlannedAttempt],
) -> AsyncIterator[str]:
    yield event("start", {"run_id": str(run_id)})
    for index, plan in enumerate(plans):
        attempt_id = (
            first_id
            if index == 0
            else await run_in_threadpool(add_fallback, engine, workspace_id, run_id, plan)
        )
        started = monotonic()
        first_token_ms = None
        revision = None
        usage = Usage()
        status = "failed"
        failure = None
        try:
            async with asyncio.timeout(MODEL_TIMEOUT), open_provider(plan.connection) as adapter:
                model = await adapter.model(plan.model)
                require(model, "stream")
                revision = model.revision
                prompt_request = ChatRequest(
                    model=model.id, messages=[Message(role="user", content=prompt)]
                )
                async for delta in adapter.stream(prompt_request):
                    if delta.usage is not None:
                        usage = delta.usage
                    if delta.text:
                        if first_token_ms is None:
                            first_token_ms = round((monotonic() - started) * 1000)
                        yield event("delta", {"text": delta.text})
            if first_token_ms is None:
                raise ProviderError("empty_response", "The provider returned no text.")
            status = "completed"
        except asyncio.CancelledError:
            status = "cancelled"
            raise
        except TimeoutError:
            failure = ProviderError(
                "timeout", "The provider did not respond in time.", retryable=True
            )
        except ProviderError as exc:
            failure = exc
        except (KeyError, TypeError, ValueError):
            failure = ProviderError(
                "invalid_response", "The provider returned an unexpected record."
            )
        finally:
            with anyio.CancelScope(shield=True):
                trace = await run_in_threadpool(
                    finish_attempt,
                    engine,
                    workspace_id,
                    attempt_id,
                    {
                        "status": status,
                        "model_revision": revision,
                        "error_code": failure.code if failure else None,
                        "first_token_ms": first_token_ms,
                        "latency_ms": round((monotonic() - started) * 1000),
                        "input_tokens": usage.input_tokens,
                        "output_tokens": usage.output_tokens,
                        "estimated_cost_usd": estimate(plan.connection, usage),
                    },
                )
        yield event("attempt", trace.model_dump(mode="json"))
        if failure is None:
            yield event("done", {"run_id": str(run_id)})
            return
        if not (failure.retryable and first_token_ms is None and index + 1 < len(plans)):
            yield event("error", {"message": str(failure)})
            return
        yield event("fallback", {"provider": plans[index + 1].connection.kind})


@router.post("/provider-tests/stream")
def start_stream(
    workspace_id: UUID, payload: StreamTest, request: Request, db: Db, auth: Auth
) -> StreamingResponse:
    workspace_scope(db, workspace_id, auth[0].id, write=True)
    settings = settings_for(request)
    primary = connection(db, workspace_id, payload.provider, settings)
    plans = [PlannedAttempt(primary, payload.model)]
    if payload.fallback:
        if payload.fallback.provider == payload.provider:
            raise HTTPException(422, "Select a different provider for fallback.")
        secondary = connection(db, workspace_id, payload.fallback.provider, settings)
        plans.append(PlannedAttempt(secondary, payload.fallback.model))
    run_id = uuid4()
    first_id = reserve(db, workspace_id, run_id, primary, payload.model)
    return StreamingResponse(
        stream_test(engine_for(request), workspace_id, run_id, first_id, payload.prompt, plans),
        media_type="text/event-stream",
        headers={"X-Accel-Buffering": "no", "Cache-Control": "no-store"},
    )


@router.get("/provider-tests/traces")
def traces(workspace_id: UUID, db: Db, auth: Auth) -> list[Trace]:
    workspace_scope(db, workspace_id, auth[0].id)
    rows = db.scalars(
        select(ProviderAttempt)
        .where(ProviderAttempt.workspace_id == workspace_id)
        .order_by(ProviderAttempt.started_at.desc(), ProviderAttempt.id.desc())
        .limit(50)
    )
    stale = datetime.now(UTC) - timedelta(seconds=MODEL_TIMEOUT + 15)
    return [
        Trace.model_validate(row).model_copy(update={"status": "interrupted"})
        if row.status == "running" and row.started_at < stale
        else Trace.model_validate(row)
        for row in rows
    ]
