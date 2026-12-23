import csv
import hmac
from datetime import UTC, datetime, timedelta
from io import StringIO
from os import environ
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, EmailStr, Field, ValidationError
from sqlalchemy import select

from novapryx.access import Auth, Db, workspace_scope
from novapryx.db import set_workspace
from novapryx.identity import lock_workspace
from novapryx.models import Lead, Membership, Role, WorkflowOutbox, WorkflowRun
from novapryx.workflows.routes import APPROVERS, OPERATORS, authorize_writer
from novapryx.workflows.runtime import audit, ready_job

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}", tags=["leads"])


class Intake(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    email: EmailStr
    name: Annotated[str, Field(min_length=1, max_length=120)]
    company: Annotated[str, Field(min_length=1, max_length=120)]
    consent: bool = False
    budget: bool = False
    timing: bool = False
    fit: bool = False
    specificity: bool = False
    notes: Annotated[str, Field(max_length=2000)] = ""


class CsvImport(BaseModel):
    data: Annotated[str, Field(max_length=50_000)]


class Webhook(BaseModel):
    payload: Annotated[str, Field(max_length=5000)]
    timestamp: int
    signature: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]


class Reconciliation(BaseModel):
    outcome: Literal["applied", "failed"]
    evidence: Annotated[str, Field(min_length=1, max_length=400)]


class LeadView(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    run_id: UUID
    email: str
    name: str
    company: str
    source: str
    owner_id: UUID
    consent: bool
    evidence: dict[str, object]
    score: int | None
    created_at: datetime
    follow_up_at: datetime | None = None


def intake(db: Db, workspace_id: UUID, actor: UUID, data: Intake, source: str) -> LeadView:
    address = str(data.email).casefold()
    existing = db.scalar(
        select(Lead).where(Lead.workspace_id == workspace_id, Lead.email == address)
    )
    if existing is not None:
        return LeadView.model_validate(existing)
    now = datetime.now(UTC)
    run = WorkflowRun(
        workspace_id=workspace_id,
        workflow="lead-qualification",
        version=1,
        created_by=actor,
        note="",
        status="queued",
        created_at=now,
    )
    db.add(run)
    db.flush()
    lead = Lead(
        workspace_id=workspace_id,
        run_id=run.id,
        name=data.name,
        company=data.company,
        email=address,
        owner_id=actor,
        consent=data.consent,
        source=source,
        created_at=now,
        evidence={
            "budget": data.budget,
            "timing": data.timing,
            "fit": data.fit,
            "specificity": data.specificity,
            "notes": data.notes,
            "rule": 1,
        },
    )
    db.add(lead)
    db.flush()
    ready_job(db, workspace_id, run.id)
    audit(db, run, "lead_received", actor=actor, note=source)
    return LeadView.model_validate(lead)


@router.get("/leads")
def leads(workspace_id: UUID, db: Db, auth: Auth) -> list[LeadView]:
    workspace_scope(db, workspace_id, auth[0].id)
    entries = list(
        db.scalars(
            select(Lead)
            .where(Lead.workspace_id == workspace_id)
            .order_by(Lead.created_at.desc())
            .limit(100)
        )
    )
    accepted = {
        run_id: finished_at
        for run_id, finished_at in db.execute(
            select(WorkflowOutbox.run_id, WorkflowOutbox.finished_at).where(
                WorkflowOutbox.workspace_id == workspace_id,
                WorkflowOutbox.run_id.in_([lead.run_id for lead in entries]),
                WorkflowOutbox.action_key == "email",
                WorkflowOutbox.status == "applied",
            )
        )
    }
    result = []
    for lead in entries:
        view = LeadView.model_validate(lead)
        sent_at = accepted.get(lead.run_id)
        if sent_at and lead.consent:
            view.follow_up_at = sent_at + timedelta(days=3)
        result.append(view)
    return result


@router.post("/leads", status_code=202)
def add_lead(workspace_id: UUID, data: Intake, db: Db, auth: Auth) -> LeadView:
    authorize_writer(db, workspace_id, auth[0].id, OPERATORS)
    return intake(db, workspace_id, auth[0].id, data, "form")


@router.post("/leads/import", status_code=202)
def import_leads(workspace_id: UUID, data: CsvImport, db: Db, auth: Auth) -> list[LeadView]:
    authorize_writer(db, workspace_id, auth[0].id, OPERATORS)
    try:
        rows = list(csv.DictReader(StringIO(data.data), strict=True))
        if not 1 <= len(rows) <= 100:
            raise HTTPException(422, "Provide between 1 and 100 lead rows.")
        parsed = [Intake.model_validate({k: v for k, v in row.items() if v != ""}) for row in rows]
    except (ValidationError, csv.Error):
        raise HTTPException(422, "CSV contains invalid lead fields.") from None
    return [intake(db, workspace_id, auth[0].id, row, "csv") for row in parsed]


@router.post("/leads/webhook", status_code=202)
def webhook(workspace_id: UUID, data: Webhook, db: Db) -> LeadView:
    secret = environ.get("NOVAPRYX_LEAD_WEBHOOK_SECRET")
    if not secret or str(workspace_id) != environ.get("NOVAPRYX_LEAD_WEBHOOK_WORKSPACE"):
        raise HTTPException(404, "Webhook not configured.")
    message = f"{workspace_id}.{data.timestamp}.{data.payload}".encode()
    expected = hmac.digest(secret.encode(), message, "sha256").hex()
    if abs(datetime.now(UTC).timestamp() - data.timestamp) > 300 or not hmac.compare_digest(
        expected, data.signature
    ):
        raise HTTPException(401, "Webhook signature or timestamp invalid.")
    try:
        actor = UUID(environ.get("NOVAPRYX_LEAD_WEBHOOK_OWNER", ""))
        lead = Intake.model_validate_json(data.payload)
    except (ValueError, ValidationError):
        raise HTTPException(422, "Webhook payload or owner invalid.") from None
    set_workspace(db, workspace_id)
    lock_workspace(db, workspace_id)
    member = db.get(Membership, (workspace_id, actor))
    if member is None or member.role == Role.VIEWER:
        raise HTTPException(403, "Webhook owner cannot create leads.")
    return intake(db, workspace_id, actor, lead, "webhook")


@router.post("/leads/{lead_id}/opt-out")
def opt_out(workspace_id: UUID, lead_id: UUID, db: Db, auth: Auth) -> LeadView:
    authorize_writer(db, workspace_id, auth[0].id, OPERATORS)
    lead = db.scalar(
        select(Lead).where(Lead.workspace_id == workspace_id, Lead.id == lead_id).with_for_update()
    )
    if lead is None:
        raise HTTPException(404, "Lead not found.")
    if lead.consent:
        lead.consent = False
        run = db.get(WorkflowRun, (workspace_id, lead.run_id))
        if run:
            audit(db, run, "lead_opted_out", actor=auth[0].id)
    return LeadView.model_validate(lead)


@router.post("/lead-deliveries/{run_id}/{kind}/reconcile", status_code=204)
def reconcile_delivery(
    workspace_id: UUID,
    run_id: UUID,
    kind: Literal["email", "slack"],
    payload: Reconciliation,
    db: Db,
    auth: Auth,
) -> None:
    authorize_writer(db, workspace_id, auth[0].id, APPROVERS)
    run = db.scalar(
        select(WorkflowRun)
        .where(
            WorkflowRun.workspace_id == workspace_id,
            WorkflowRun.id == run_id,
            WorkflowRun.workflow == "lead-qualification",
        )
        .with_for_update()
    )
    if run is None:
        raise HTTPException(404, "Lead run not found.")
    actions = {
        row.action_key: row
        for row in db.scalars(
            select(WorkflowOutbox)
            .where(
                WorkflowOutbox.workspace_id == workspace_id,
                WorkflowOutbox.run_id == run_id,
            )
            .with_for_update()
        )
    }
    action = actions.get(kind)
    if action is None or action.status != "needs_review" or not payload.evidence.strip():
        raise HTTPException(
            409, "A delivery in need of review and supporting evidence are required."
        )
    action.status = payload.outcome
    action.finished_at = datetime.now(UTC)
    audit(
        db,
        run,
        f"{kind}_reconciled_{payload.outcome}",
        actor=auth[0].id,
        note=payload.evidence.strip(),
    )
    if run.status == "needs_review":
        statuses = [row.status for row in actions.values()]
        if "needs_review" not in statuses:
            run.status = (
                "completed"
                if len(statuses) == 2 and all(status == "applied" for status in statuses)
                else "delivery_issue"
            )
