from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from sqlalchemy import delete, func, select

from novapryx.access import Auth, Db, workspace_scope
from novapryx.identity import lock_workspace
from novapryx.models import (
    Membership,
    Role,
    WorkflowApproval,
    WorkflowAuditEvent,
    WorkflowJob,
    WorkflowRun,
    WorkflowVersion,
)
from novapryx.workflows.runtime import audit, load_approval, locked_run, ready_job, snapshot_digest

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}", tags=["workflows"])
APPROVERS = {Role.ADMIN, Role.MANAGER}
OPERATORS = APPROVERS | {Role.OPERATOR}


class StartNote(BaseModel):
    model_config = ConfigDict(extra="forbid")
    note: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class Decision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    decision: Literal["approved", "rejected"]
    digest: Annotated[str, Field(pattern=r"^[0-9a-f]{64}$")]


class RunView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    created_by: UUID
    workflow: str
    version: int
    status: str
    created_at: datetime
    finished_at: datetime | None


class ApprovalView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    run_id: UUID
    digest: str
    status: str
    snapshot: dict[str, object]
    revision: int
    edited_by: UUID | None
    decided_by: UUID | None
    decided_at: datetime | None


class AuditView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    event: str
    actor_id: UUID | None
    note: str | None
    created_at: datetime


class Detail(BaseModel):
    run: RunView
    approval: ApprovalView | None
    events: list[AuditView]


class MonitorEvent(AuditView):
    run_id: UUID


class WorkflowMonitor(BaseModel):
    totals: dict[str, int]
    events: list[MonitorEvent]


class WorkflowDefinitionView(BaseModel):
    name: str
    version: int
    definition: dict[str, object]
    run_count: int


@router.get("/workflows")
def workflow_definitions(workspace_id: UUID, db: Db, auth: Auth) -> list[WorkflowDefinitionView]:
    workspace_scope(db, workspace_id, auth[0].id)
    counts = {
        (wf, ver): count
        for wf, ver, count in db.execute(
            select(WorkflowRun.workflow, WorkflowRun.version, func.count())
            .where(WorkflowRun.workspace_id == workspace_id)
            .group_by(WorkflowRun.workflow, WorkflowRun.version)
        )
    }
    versions = db.scalars(
        select(WorkflowVersion).order_by(WorkflowVersion.name, WorkflowVersion.version.desc())
    )
    return [
        WorkflowDefinitionView(
            name=item.name,
            version=item.version,
            definition=item.definition,
            run_count=counts.get((item.name, item.version), 0),
        )
        for item in versions
    ]


@router.get("/workflow-monitor")
def workflow_monitor(workspace_id: UUID, db: Db, auth: Auth) -> WorkflowMonitor:
    workspace_scope(db, workspace_id, auth[0].id)
    totals = {
        status: count
        for status, count in db.execute(
            select(WorkflowRun.status, func.count())
            .where(
                WorkflowRun.workspace_id == workspace_id,
            )
            .group_by(WorkflowRun.status)
        )
    }
    events = db.scalars(
        select(WorkflowAuditEvent)
        .where(
            WorkflowAuditEvent.workspace_id == workspace_id,
        )
        .order_by(WorkflowAuditEvent.created_at.desc(), WorkflowAuditEvent.id.desc())
        .limit(20)
    )
    return WorkflowMonitor(
        totals=totals, events=[MonitorEvent.model_validate(event) for event in events]
    )


def authorize_writer(db: Db, workspace_id: UUID, actor: UUID, roles: set[Role]) -> None:
    workspace_scope(db, workspace_id, actor)
    lock_workspace(db, workspace_id)
    role = db.scalar(
        select(Membership.role).where(
            Membership.workspace_id == workspace_id,
            Membership.user_id == actor,
        )
    )
    if role not in roles:
        raise HTTPException(403, "Your workspace role cannot perform this action.")


@router.post("/workflow-runs", status_code=202)
def submit_note(workspace_id: UUID, payload: StartNote, db: Db, auth: Auth) -> RunView:
    actor = auth[0].id
    authorize_writer(db, workspace_id, actor, OPERATORS)
    run = WorkflowRun(
        workspace_id=workspace_id,
        workflow="workspace-note",
        version=1,
        created_by=actor,
        note=payload.note,
        status="queued",
        created_at=datetime.now(UTC),
    )
    db.add(run)
    db.flush()
    ready_job(db, workspace_id, run.id)
    audit(db, run, "run_queued", actor=actor)
    return RunView.model_validate(run)


@router.get("/workflow-runs")
def runs(workspace_id: UUID, db: Db, auth: Auth, status: str | None = None) -> list[RunView]:
    workspace_scope(db, workspace_id, auth[0].id)
    query = select(WorkflowRun).where(WorkflowRun.workspace_id == workspace_id)
    if status:
        query = query.where(WorkflowRun.status == status)
    return [
        RunView.model_validate(run)
        for run in db.scalars(
            query.order_by(WorkflowRun.created_at.desc(), WorkflowRun.id.desc()).limit(50)
        )
    ]


@router.get("/workflow-runs/{run_id}")
def detail(workspace_id: UUID, run_id: UUID, db: Db, auth: Auth) -> Detail:
    role = workspace_scope(db, workspace_id, auth[0].id)
    run = db.get(WorkflowRun, (workspace_id, run_id))
    if run is None:
        raise HTTPException(404, "Workflow run not found.")
    approval = (
        load_approval(db, workspace_id, run_id)
        if (role in APPROVERS or auth[0].id == run.created_by)
        else None
    )
    events = db.scalars(
        select(WorkflowAuditEvent)
        .where(
            WorkflowAuditEvent.workspace_id == workspace_id,
            WorkflowAuditEvent.run_id == run_id,
        )
        .order_by(WorkflowAuditEvent.created_at, WorkflowAuditEvent.id)
    )
    return Detail(
        run=RunView.model_validate(run),
        approval=ApprovalView.model_validate(approval) if approval else None,
        events=[AuditView.model_validate(row) for row in events],
    )


@router.post("/workflow-approvals/{approval_id}/decision")
def decide(
    workspace_id: UUID, approval_id: UUID, payload: Decision, db: Db, auth: Auth
) -> ApprovalView:
    actor = auth[0].id
    authorize_writer(db, workspace_id, actor, APPROVERS)
    approval = db.get(WorkflowApproval, (workspace_id, approval_id))
    if approval is None:
        raise HTTPException(404, "Approval not found.")
    run = locked_run(db, workspace_id, approval.run_id)
    if run is None:
        raise HTTPException(404, "Run not found.")
    if actor in (run.created_by, approval.edited_by):
        raise HTTPException(403, "A different teammate must review this action.")
    if payload.digest != approval.digest or snapshot_digest(approval.snapshot) != approval.digest:
        raise HTTPException(409, "The approval version does not match. Refresh and review again.")
    if approval.status == payload.decision:
        return ApprovalView.model_validate(approval)
    if approval.status != "pending" or run.status != "waiting_approval":
        raise HTTPException(409, "This run is not awaiting that decision.")
    approval.status = payload.decision
    approval.decided_by = actor
    approval.decided_at = datetime.now(UTC)
    run.status = "queued"
    ready_job(db, workspace_id, run.id)
    audit(db, run, "approval_" + payload.decision, actor=actor)
    return ApprovalView.model_validate(approval)


@router.post("/workflow-runs/{run_id}/retry")
def retry_run(workspace_id: UUID, run_id: UUID, db: Db, auth: Auth) -> RunView:
    actor = auth[0].id
    authorize_writer(db, workspace_id, actor, OPERATORS)
    run = locked_run(db, workspace_id, run_id)
    if run is None:
        raise HTTPException(404, "Workflow run not found.")
    if run.status not in {"failed", "delivery_issue"}:
        raise HTTPException(409, "Only failed or delivery-issue runs can be retried.")
    run.status = "queued"
    run.finished_at = None
    ready_job(db, workspace_id, run.id)
    audit(db, run, "run_retried", actor=actor)
    return RunView.model_validate(run)


@router.post("/workflow-runs/{run_id}/cancel")
def cancel_run(workspace_id: UUID, run_id: UUID, db: Db, auth: Auth) -> RunView:
    actor = auth[0].id
    authorize_writer(db, workspace_id, actor, OPERATORS)
    run = locked_run(db, workspace_id, run_id)
    if run is None:
        raise HTTPException(404, "Workflow run not found.")
    if run.status not in {"queued", "waiting_approval"}:
        raise HTTPException(409, "Only queued or awaiting-approval runs can be cancelled.")
    run.status = "cancelled"
    run.finished_at = datetime.now(UTC)
    approval = load_approval(db, workspace_id, run.id)
    if approval and approval.status == "pending":
        approval.status = "cancelled"
        approval.decided_by = actor
        approval.decided_at = datetime.now(UTC)
    db.execute(
        delete(WorkflowJob).where(
            WorkflowJob.workspace_id == workspace_id, WorkflowJob.run_id == run.id
        )
    )
    audit(db, run, "run_cancelled", actor=actor)
    return RunView.model_validate(run)
