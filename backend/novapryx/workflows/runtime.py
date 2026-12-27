import asyncio
import json
from collections.abc import Generator, Hashable, Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from hashlib import sha256
from os import environ
from typing import Literal, TypedDict
from uuid import UUID

import psycopg
from langchain_core.runnables import RunnableConfig, RunnableLambda
from langgraph.checkpoint.postgres import PostgresSaver
from langgraph.graph import START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.types import Command, interrupt
from psycopg.rows import DictRow, dict_row
from pydantic import BaseModel
from sqlalchemy import select, text
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from novapryx.db import database_url, set_workspace, transaction
from novapryx.models import (
    LeadSettings,
    WorkflowApproval,
    WorkflowAuditEvent,
    WorkflowJob,
    WorkflowOutbox,
    WorkflowRun,
    WorkflowVersion,
)
from novapryx.workflows.lead_actions import (
    delivery_authorized,
    email_snapshot,
    extract,
    find_lead,
    score_lead,
    slack,
    smtp,
)

Disposition = Literal["approved", "rejected"]
Action = Literal["prepare_note", "prepare_lead", "review", "enqueue_note", "enqueue_lead"]


class WorkflowDefinition(BaseModel):
    entry: str
    nodes: dict[str, Action]
    edges: list[tuple[str, str]]
    branches: dict[str, dict[str, str]]


class RunState(TypedDict, total=False):
    run_id: str
    approval_id: str
    decision: Disposition


class TenantCheckpointer(PostgresSaver):
    def __init__(self, conn: psycopg.Connection[DictRow], workspace_id: UUID):
        super().__init__(conn)
        self.scoped_connection = conn
        self.workspace_id = workspace_id

    @contextmanager
    def _cursor(self, *, pipeline: bool = False) -> Generator[psycopg.Cursor[DictRow], None, None]:
        # Each saver call commits independently and establishes transaction-local tenant context.
        with self.lock, self.scoped_connection.transaction():
            with self.scoped_connection.cursor(binary=True, row_factory=dict_row) as cursor:
                cursor.execute(
                    "SELECT set_config('novapryx.workspace_id', %s, true)",
                    (str(self.workspace_id),),
                )
                yield cursor


@contextmanager
def checkpointer(workspace_id: UUID) -> Iterator[TenantCheckpointer]:
    dsn = database_url("api").set(drivername="postgresql").render_as_string(hide_password=False)
    with psycopg.connect(dsn, autocommit=True, row_factory=dict_row, connect_timeout=5) as conn:
        yield TenantCheckpointer(conn, workspace_id)


@contextmanager
def scoped(engine: Engine, workspace_id: UUID) -> Iterator[Session]:
    with transaction(engine) as db:
        set_workspace(db, workspace_id)
        yield db


def snapshot_digest(snapshot: dict[str, object]) -> str:
    raw = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return sha256(raw.encode()).hexdigest()


def audit(
    db: Session,
    run: WorkflowRun,
    name: str,
    *,
    actor: UUID | None = None,
    note: str | None = None,
    outbox: UUID | None = None,
) -> None:
    db.add(
        WorkflowAuditEvent(
            workspace_id=run.workspace_id,
            run_id=run.id,
            event=name,
            actor_id=actor,
            note=note,
            outbox_id=outbox,
            created_at=datetime.now(UTC),
        )
    )


def locked_run(db: Session, workspace_id: UUID, run_id: UUID) -> WorkflowRun | None:
    return db.scalar(
        select(WorkflowRun)
        .where(
            WorkflowRun.workspace_id == workspace_id,
            WorkflowRun.id == run_id,
        )
        .with_for_update()
    )


def ready_job(db: Session, workspace_id: UUID, run_id: UUID) -> None:
    stmt = insert(WorkflowJob).values(
        workspace_id=workspace_id,
        run_id=run_id,
        ready_at=datetime.now(UTC),
        failures=0,
    )
    db.execute(
        stmt.on_conflict_do_update(
            index_elements=[WorkflowJob.workspace_id, WorkflowJob.run_id],
            set_={"ready_at": stmt.excluded.ready_at, "failures": 0},
        )
    )


def load_approval(db: Session, workspace_id: UUID, run_id: UUID) -> WorkflowApproval | None:
    return db.scalar(
        select(WorkflowApproval)
        .where(
            WorkflowApproval.workspace_id == workspace_id,
            WorkflowApproval.run_id == run_id,
            WorkflowApproval.node_key == "review",
        )
        .order_by(WorkflowApproval.revision.desc())
        .limit(1)
    )


def compile_workflow(
    engine: Engine,
    run: WorkflowRun,
    definition: WorkflowDefinition,
    saver: TenantCheckpointer,
) -> CompiledStateGraph[RunState, None, RunState, RunState]:
    workspace_id = run.workspace_id

    def prepare(_state: RunState) -> RunState:
        with scoped(engine, workspace_id) as db:
            existing = load_approval(db, workspace_id, run.id)
            if existing is None:
                snapshot: dict[str, object] = {"action": "publish_workspace_note", "note": run.note}
                if run.workflow == "lead-qualification":
                    lead = find_lead(db, run)
                    lead.score = score_lead(lead)
                    quotes = asyncio.run(extract(db, lead))
                    audit(
                        db,
                        run,
                        "lead_qualified",
                        note=f"Score {lead.score}/100. " + " · ".join(quotes),
                    )
                    snapshot = email_snapshot(lead)
                existing = WorkflowApproval(
                    workspace_id=workspace_id,
                    run_id=run.id,
                    node_key="review",
                    snapshot=snapshot,
                    digest=snapshot_digest(snapshot),
                    status="pending",
                )
                db.add(existing)
                db.flush()
                if run.workflow == "lead-qualification":
                    notification: dict[str, object] = {
                        "channel": environ.get("NOVAPRYX_SLACK_CHANNEL", ""),
                        "text": f"Lead review ready. Open NovaPryx and locate run {run.id}.",
                    }
                    queue_action(db, run, existing, "slack", notification)
            return {"approval_id": str(existing.id)}

    def review(state: RunState) -> RunState:
        decision = interrupt({"approval_id": state["approval_id"]})
        if isinstance(decision, dict):
            outcome = decision["outcome"]
            approval_id = str(UUID(decision["approval_id"]))
            if outcome == "approved" or outcome == "rejected":
                return {"approval_id": approval_id, "decision": outcome}
            raise ValueError("The approval decision is not valid.")
        if decision not in {"approved", "rejected"}:
            raise ValueError("The approval decision is not valid.")
        return {"decision": decision}

    def enqueue(state: RunState) -> RunState:
        with scoped(engine, workspace_id) as db:
            review_row = db.get(WorkflowApproval, (workspace_id, UUID(state["approval_id"])))
            if (
                review_row is None
                or review_row.run_id != run.id
                or review_row.status != "approved"
                or snapshot_digest(review_row.snapshot) != review_row.digest
            ):
                raise ValueError("The saved approval does not match the action.")
            key = "email" if run.workflow == "lead-qualification" else "publish-note"
            queue_action(db, run, review_row, key, review_row.snapshot)
        return {}

    def disposition(state: RunState) -> Disposition:
        return state["decision"]

    implementations = {
        "prepare_note": prepare,
        "prepare_lead": prepare,
        "review": review,
        "enqueue_note": enqueue,
        "enqueue_lead": enqueue,
    }
    graph = StateGraph(RunState)
    for name, kind in definition.nodes.items():
        graph.add_node(name, RunnableLambda(implementations[kind]))
    graph.add_edge(START, definition.entry)
    for source, target in definition.edges:
        graph.add_edge(source, target)
    for source, destinations in definition.branches.items():
        paths: dict[Hashable, str] = {name: target for name, target in destinations.items()}
        graph.add_conditional_edges(source, disposition, paths)
    return graph.compile(checkpointer=saver)


def queue_action(
    db: Session,
    run: WorkflowRun,
    approval: WorkflowApproval,
    key: str,
    snapshot: dict[str, object],
) -> None:
    db.execute(
        insert(WorkflowOutbox)
        .values(
            workspace_id=run.workspace_id,
            run_id=run.id,
            approval_id=approval.id,
            action_key=key,
            snapshot=snapshot,
            digest=snapshot_digest(snapshot),
            status="pending",
            created_at=datetime.now(UTC),
        )
        .on_conflict_do_nothing(
            index_elements=[
                WorkflowOutbox.workspace_id,
                WorkflowOutbox.run_id,
                WorkflowOutbox.action_key,
            ]
        )
    )


def deliver(engine: Engine, run: WorkflowRun, key: str) -> str:
    with scoped(engine, run.workspace_id) as db:
        action = db.scalar(
            select(WorkflowOutbox)
            .where(
                WorkflowOutbox.workspace_id == run.workspace_id,
                WorkflowOutbox.run_id == run.id,
                WorkflowOutbox.action_key == key,
            )
            .with_for_update()
        )
        if action is None:
            raise RuntimeError("No queued delivery.")
        if action.status == "dispatching":
            action.status = "needs_review"
            action.finished_at = datetime.now(UTC)
            audit(db, run, f"{key}_needs_review", outbox=action.id)
        if action.status != "pending":
            return action.status
        settings = db.get(LeadSettings, run.workspace_id)
        enabled = settings is None or (
            settings.email_enabled if key == "email" else settings.slack_enabled
        )
        lead = find_lead(db, run, lock=True)
        approval = load_approval(db, run.workspace_id, run.id)
        reason = None
        if not delivery_authorized(run.workspace_id):
            reason = "This deployment does not authorize delivery for this workspace."
        elif not enabled:
            reason = "This delivery channel is disabled in workspace settings."
        elif not lead.consent:
            reason = "The lead has no current delivery consent."
        elif not (
            approval
            and approval.status == "approved"
            and approval.digest == snapshot_digest(approval.snapshot)
            and action.digest == snapshot_digest(action.snapshot)
            and (
                key != "email"
                or (
                    approval.id == action.approval_id
                    and approval.digest == action.digest
                    and action.snapshot["recipient"] == lead.email
                )
            )
        ):
            reason = "The queued action does not match a current human approval."
        if reason:
            action.status = "blocked"
            action.finished_at = datetime.now(UTC)
            audit(db, run, f"{key}_blocked", outbox=action.id, note=reason)
            return action.status
        action.status = "dispatching"
        action_id, snapshot = action.id, action.snapshot
    result = smtp(snapshot) if key == "email" else slack(snapshot)
    with scoped(engine, run.workspace_id) as db:
        action = db.get(WorkflowOutbox, (run.workspace_id, action_id))
        if action is None:
            raise RuntimeError("Delivery record disappeared.")
        action.status = result
        action.finished_at = datetime.now(UTC)
        note = {
            "blocked": "The destination or sender is missing or differs from the queued action.",
            "failed": "The provider rejected the request. Check settings before a new delivery.",
            "needs_review": "Provider acceptance is uncertain. Reconcile before sending again.",
        }.get(result)
        audit(db, run, f"{key}_{result}", outbox=action.id, note=note)
    return result


def reconcile(
    engine: Engine,
    workspace_id: UUID,
    run_id: UUID,
    interrupted: bool,
    lead_outcome: str | None = None,
) -> None:
    with scoped(engine, workspace_id) as db:
        run = locked_run(db, workspace_id, run_id)
        if run is None:
            return
        job = db.get(WorkflowJob, (workspace_id, run_id))
        approval = load_approval(db, workspace_id, run_id)
        if approval is None:
            raise RuntimeError("Workflow checkpoint has no approval record.")
        if interrupted:
            run.status = "waiting_approval"
            audit(db, run, "approval_requested")
        elif approval.status == "rejected":
            run.status = "rejected"
            run.finished_at = datetime.now(UTC)
        elif lead_outcome is not None:
            run.status = lead_outcome
            run.finished_at = datetime.now(UTC)
        else:
            action = db.scalar(
                select(WorkflowOutbox)
                .where(
                    WorkflowOutbox.workspace_id == workspace_id,
                    WorkflowOutbox.run_id == run_id,
                    WorkflowOutbox.action_key == "publish-note",
                )
                .with_for_update()
            )
            if action is None:
                raise RuntimeError("Workflow halted before it queued the approved action.")
            if action.status == "pending":
                if (
                    approval.status != "approved"
                    or action.approval_id != approval.id
                    or action.digest != approval.digest
                    or snapshot_digest(action.snapshot) != approval.digest
                ):
                    raise ValueError("The outbox entry does not match the approved action.")
                # Publication and outbox success commit together for this internal action.
                audit(
                    db,
                    run,
                    "workspace_note_published",
                    actor=approval.decided_by,
                    note=run.note,
                    outbox=action.id,
                )
                action.status = "applied"
                action.finished_at = datetime.now(UTC)
            if action.status != "applied":
                raise RuntimeError("The outbox entry requires review.")
            run.status = "completed"
            run.finished_at = datetime.now(UTC)
        if job:
            db.delete(job)


def record_failure(engine: Engine, workspace_id: UUID, run_id: UUID) -> None:
    with scoped(engine, workspace_id) as db:
        run = locked_run(db, workspace_id, run_id)
        job = db.get(WorkflowJob, (workspace_id, run_id))
        if run is None or job is None:
            return
        job.failures += 1
        if job.failures >= 5:
            run.status = "failed"
            run.finished_at = datetime.now(UTC)
            audit(db, run, "retry_limit_reached")
            db.delete(job)
        else:
            job.ready_at = datetime.now(UTC) + timedelta(seconds=min(2**job.failures, 30))


def process(engine: Engine, workspace_id: UUID, run_id: UUID) -> None:
    with engine.begin() as lock:
        if not lock.scalar(
            text("SELECT pg_try_advisory_xact_lock(hashtextextended(:run, 0))"),
            {"run": str(run_id)},
        ):
            return
        with scoped(engine, workspace_id) as db:
            job = db.get(WorkflowJob, (workspace_id, run_id))
            run = db.get(WorkflowRun, (workspace_id, run_id))
            if run is None or job is None or job.ready_at > datetime.now(UTC):
                return
            version = db.get(WorkflowVersion, (run.workflow, run.version))
            if version is None:
                raise RuntimeError("Published workflow version was not found.")
            definition = WorkflowDefinition.model_validate(version.definition)
            approval = load_approval(db, workspace_id, run_id)

        with checkpointer(workspace_id) as saver:
            graph = compile_workflow(engine, run, definition, saver)
            config: RunnableConfig = {"configurable": {"thread_id": f"{workspace_id}:{run_id}"}}
            saved = graph.get_state(config)
            if saved.interrupts:
                if approval and approval.status in {"approved", "rejected"}:
                    graph.invoke(
                        Command(
                            resume={"approval_id": str(approval.id), "outcome": approval.status}
                        ),
                        config,
                        durability="sync",
                    )
            elif saved.next:
                graph.invoke(None, config, durability="sync")
            elif not saved.values:
                graph.invoke({"run_id": str(run_id)}, config, durability="sync")
            paused = bool(graph.get_state(config).interrupts)
        outcome = None
        if (
            run.workflow == "lead-qualification"
            and not paused
            and approval
            and approval.status == "approved"
        ):
            notified = deliver(engine, run, "slack")
            sent = deliver(engine, run, "email")
            outcome = (
                "completed"
                if sent == notified == "applied"
                else ("needs_review" if "needs_review" in (sent, notified) else "delivery_issue")
            )
        reconcile(engine, workspace_id, run_id, paused, outcome)
