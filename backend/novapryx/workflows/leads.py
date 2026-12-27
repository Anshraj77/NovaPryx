import csv
import hmac
from datetime import UTC, date, datetime, time, timedelta
from io import StringIO
from os import environ
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import (
    BaseModel,
    ConfigDict,
    EmailStr,
    Field,
    StringConstraints,
    ValidationError,
    computed_field,
)
from sqlalchemy import ColumnElement, Select, and_, func, or_, select

from novapryx.access import Auth, Db, workspace_scope
from novapryx.db import set_workspace
from novapryx.identity import lock_workspace
from novapryx.models import (
    Lead,
    LeadSettings,
    Membership,
    Role,
    WorkflowApproval,
    WorkflowAuditEvent,
    WorkflowOutbox,
    WorkflowRun,
)
from novapryx.workflows.lead_actions import classify_score, delivery_authorized
from novapryx.workflows.routes import (
    APPROVERS,
    OPERATORS,
    ApprovalView,
    AuditView,
    authorize_writer,
)
from novapryx.workflows.runtime import audit, load_approval, locked_run, ready_job, snapshot_digest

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


class DraftRevision(BaseModel):
    model_config = ConfigDict(extra="forbid")
    approval_id: UUID
    subject: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=160,
            pattern=r"^[^\r\n\x00]+$",
        ),
    ]
    body: Annotated[str, Field(min_length=1, max_length=4000, pattern=r"^[^\x00]+$")]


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

    @computed_field  # type: ignore[prop-decorator]
    @property
    def score_band(self) -> Literal["Awaiting score", "Cold", "Warm", "Hot"]:
        return classify_score(self.score)


class LeadRecord(LeadView):
    status: str


class LeadFilters(BaseModel):
    q: str = Field(default="", max_length=254)
    band: Literal["unscored", "cold", "warm", "hot"] | None = None
    status: str | None = Field(default=None, max_length=24)
    owner: UUID | None = None
    consent: bool | None = None
    since: date | None = None
    until: date | None = None
    sort: Literal["newest", "oldest", "score", "name"] = "newest"
    page: int = Field(default=1, ge=1, le=100000)


class LeadPage(BaseModel):
    records: list[LeadRecord]
    total: int
    page_size: int


class Assignment(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner_id: UUID | None


class DeliveryControls(BaseModel):
    model_config = ConfigDict(extra="forbid")
    slack_enabled: bool
    email_enabled: bool


class LeadSettingsView(Assignment, DeliveryControls):
    delivery_authorized: bool


class Funnel(BaseModel):
    received: int
    scored: int
    approved: int
    accepted: int


class ScoreBreakdown(BaseModel):
    fit: int
    budget: int
    timing: int
    specificity: int
    total: int | None
    band: str
    rule: int
    quotes: list[str]
    notes: str


class LeadDetail(BaseModel):
    lead: LeadRecord
    score_breakdown: ScoreBreakdown
    approval: ApprovalView | None
    events: list[AuditView]


class LeadUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    owner_id: UUID | None = None
    consent: bool | None = None


class BulkAssign(BaseModel):
    model_config = ConfigDict(extra="forbid")
    lead_ids: Annotated[list[UUID], Field(min_length=1, max_length=100)]
    owner_id: UUID


def lead_settings(db: Db, workspace_id: UUID) -> LeadSettings:
    return db.get(LeadSettings, workspace_id) or LeadSettings(
        workspace_id=workspace_id,
        owner_id=None,
        slack_enabled=True,
        email_enabled=True,
    )


@router.get("/lead-settings")
def settings_view(workspace_id: UUID, db: Db, auth: Auth) -> LeadSettingsView:
    workspace_scope(db, workspace_id, auth[0].id)
    settings = lead_settings(db, workspace_id)
    return LeadSettingsView(
        owner_id=settings.owner_id,
        slack_enabled=settings.slack_enabled,
        email_enabled=settings.email_enabled,
        delivery_authorized=delivery_authorized(workspace_id),
    )


@router.put("/lead-settings/assignment", status_code=204)
def save_assignment(workspace_id: UUID, body: Assignment, db: Db, auth: Auth) -> None:
    authorize_writer(db, workspace_id, auth[0].id, APPROVERS)
    if body.owner_id:
        member = db.get(Membership, (workspace_id, body.owner_id))
        if member is None or member.role not in OPERATORS:
            raise HTTPException(422, "Choose an eligible workspace member.")
    settings = lead_settings(db, workspace_id)
    settings.owner_id = body.owner_id
    db.add(settings)


@router.put("/lead-settings/integrations", status_code=204)
def save_integrations(workspace_id: UUID, body: DeliveryControls, db: Db, auth: Auth) -> None:
    workspace_scope(db, workspace_id, auth[0].id, write=True)
    settings = lead_settings(db, workspace_id)
    settings.slack_enabled = body.slack_enabled
    settings.email_enabled = body.email_enabled
    db.add(settings)


@router.get("/lead-funnel")
def funnel(workspace_id: UUID, db: Db, auth: Auth) -> Funnel:
    workspace_scope(db, workspace_id, auth[0].id)
    approved = (
        select(WorkflowApproval.id)
        .where(
            WorkflowApproval.workspace_id == Lead.workspace_id,
            WorkflowApproval.run_id == Lead.run_id,
            WorkflowApproval.node_key == "review",
            WorkflowApproval.status == "approved",
        )
        .exists()
    )
    accepted = (
        select(WorkflowOutbox.id)
        .where(
            WorkflowOutbox.workspace_id == Lead.workspace_id,
            WorkflowOutbox.run_id == Lead.run_id,
            WorkflowOutbox.action_key == "email",
            WorkflowOutbox.status == "applied",
        )
        .exists()
    )
    received, scored, reviewed, sent = db.execute(
        select(
            func.count(Lead.id),
            func.count(Lead.score),
            func.count(Lead.id).filter(approved),
            func.count(Lead.id).filter(accepted),
        ).where(Lead.workspace_id == workspace_id)
    ).one()
    return Funnel(received=received, scored=scored, approved=reviewed, accepted=sent)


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
    settings = lead_settings(db, workspace_id)
    assignee = db.get(Membership, (workspace_id, settings.owner_id)) if settings.owner_id else None
    lead = Lead(
        workspace_id=workspace_id,
        run_id=run.id,
        name=data.name,
        company=data.company,
        email=address,
        owner_id=assignee.user_id if assignee and assignee.role in OPERATORS else actor,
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


def lead_records_query(workspace_id: UUID, filters: LeadFilters) -> Select[Lead, str]:
    query = (
        select(Lead, WorkflowRun.status)
        .join(
            WorkflowRun,
            and_(Lead.workspace_id == WorkflowRun.workspace_id, Lead.run_id == WorkflowRun.id),
        )
        .where(Lead.workspace_id == workspace_id)
    )
    if term := filters.q.strip():
        query = query.where(
            or_(
                *(
                    field.icontains(term, autoescape=True)
                    for field in (Lead.name, Lead.email, Lead.company)
                )
            )
        )
    if filters.band:
        query = query.where(
            {
                "unscored": Lead.score.is_(None),
                "cold": Lead.score < 50,
                "warm": Lead.score.between(50, 74),
                "hot": Lead.score >= 75,
            }[filters.band]
        )
    if filters.status:
        query = query.where(WorkflowRun.status == filters.status)
    if filters.owner:
        query = query.where(Lead.owner_id == filters.owner)
    if filters.consent is not None:
        query = query.where(Lead.consent.is_(filters.consent))
    if filters.since and filters.until and filters.since > filters.until:
        raise HTTPException(422, "The start date must precede the end date.")
    if filters.since:
        query = query.where(Lead.created_at >= datetime.combine(filters.since, time.min, UTC))
    if filters.until:
        query = query.where(Lead.created_at <= datetime.combine(filters.until, time.max, UTC))
    return query


def lead_order(filters: LeadFilters) -> ColumnElement[Any]:
    ordering: dict[str, ColumnElement[Any]] = {
        "newest": Lead.created_at.desc(),
        "oldest": Lead.created_at.asc(),
        "score": Lead.score.desc().nulls_last(),
        "name": func.lower(Lead.name).asc(),
    }
    return ordering[filters.sort]


@router.get("/lead-records")
def lead_records(
    workspace_id: UUID, db: Db, auth: Auth, filters: Annotated[LeadFilters, Query()]
) -> LeadPage:
    workspace_scope(db, workspace_id, auth[0].id)
    query = lead_records_query(workspace_id, filters)
    total = db.scalar(select(func.count()).select_from(query.subquery())) or 0
    limit = 20
    delivered = (
        select(WorkflowOutbox.finished_at)
        .where(
            WorkflowOutbox.workspace_id == Lead.workspace_id,
            WorkflowOutbox.run_id == Lead.run_id,
            WorkflowOutbox.action_key == "email",
            WorkflowOutbox.status == "applied",
        )
        .scalar_subquery()
    )
    rows = db.execute(
        query.add_columns(delivered)
        .order_by(lead_order(filters), Lead.id)
        .offset((filters.page - 1) * limit)
        .limit(limit)
    )
    records = []
    for row, status, sent_at in rows:
        record = LeadRecord(
            **LeadView.model_validate(row).model_dump(exclude={"score_band"}), status=status
        )
        if sent_at and row.consent:
            record.follow_up_at = sent_at + timedelta(days=3)
        records.append(record)
    return LeadPage(records=records, total=total, page_size=limit)


def csv_cell(value: str) -> str:
    return (
        "'" + value
        if value.lstrip().startswith(("=", "+", "-", "@")) or value.startswith(("\t", "\r", "\n"))
        else value
    )


@router.get("/lead-records/export")
def export_lead_records(
    workspace_id: UUID, db: Db, auth: Auth, filters: Annotated[LeadFilters, Query()]
) -> Response:
    workspace_scope(db, workspace_id, auth[0].id)
    query = lead_records_query(workspace_id, filters).order_by(lead_order(filters), Lead.id)
    rows = db.execute(query.limit(10001)).all()
    if len(rows) > 10000:
        raise HTTPException(422, "Narrow the filters to export at most 10,000 leads.")
    output = StringIO()
    writer = csv.writer(output)
    writer.writerow(
        ["Name", "Email", "Company", "Score", "Status", "Owner ID", "Consent", "Created at (UTC)"]
    )
    for lead, status in rows:
        writer.writerow(
            [
                csv_cell(lead.name),
                csv_cell(lead.email),
                csv_cell(lead.company),
                lead.score,
                status,
                lead.owner_id,
                lead.consent,
                lead.created_at.isoformat(),
            ]
        )
    return Response(
        output.getvalue(),
        media_type="text/csv",
        headers={
            "Content-Disposition": 'attachment; filename="novapryx-leads.csv"',
            "Cache-Control": "no-store",
        },
    )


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


@router.get("/leads/{lead_id}")
def lead_detail(workspace_id: UUID, lead_id: UUID, db: Db, auth: Auth) -> LeadDetail:
    role = workspace_scope(db, workspace_id, auth[0].id)
    lead = db.scalar(select(Lead).where(Lead.workspace_id == workspace_id, Lead.id == lead_id))
    if lead is None:
        raise HTTPException(404, "Lead not found.")
    run = db.get(WorkflowRun, (workspace_id, lead.run_id))
    status = run.status if run else "unknown"
    sent_at = db.scalar(
        select(WorkflowOutbox.finished_at).where(
            WorkflowOutbox.workspace_id == workspace_id,
            WorkflowOutbox.run_id == lead.run_id,
            WorkflowOutbox.action_key == "email",
            WorkflowOutbox.status == "applied",
        )
    )
    record = LeadRecord(
        **LeadView.model_validate(lead).model_dump(exclude={"score_band"}),
        status=status,
    )
    if sent_at and lead.consent:
        record.follow_up_at = sent_at + timedelta(days=3)
    ev = lead.evidence
    raw_quotes = ev.get("quotes")
    quotes = [str(item) for item in raw_quotes] if isinstance(raw_quotes, list) else []
    raw_rule = ev.get("rule")
    rule = raw_rule if isinstance(raw_rule, int) else 1
    breakdown = ScoreBreakdown(
        fit=40 if ev.get("fit") is True else 0,
        budget=25 if ev.get("budget") is True else 0,
        timing=20 if ev.get("timing") is True else 0,
        specificity=15 if ev.get("specificity") is True else 0,
        total=lead.score,
        band=classify_score(lead.score),
        rule=rule,
        quotes=quotes,
        notes=str(ev.get("notes", "")),
    )
    approval = (
        load_approval(db, workspace_id, lead.run_id)
        if run and (role in APPROVERS or auth[0].id == run.created_by)
        else None
    )
    events = db.scalars(
        select(WorkflowAuditEvent)
        .where(
            WorkflowAuditEvent.workspace_id == workspace_id,
            WorkflowAuditEvent.run_id == lead.run_id,
        )
        .order_by(WorkflowAuditEvent.created_at, WorkflowAuditEvent.id)
    )
    return LeadDetail(
        lead=record,
        score_breakdown=breakdown,
        approval=ApprovalView.model_validate(approval) if approval else None,
        events=[AuditView.model_validate(item) for item in events],
    )


@router.patch("/leads/{lead_id}")
def update_lead(
    workspace_id: UUID, lead_id: UUID, payload: LeadUpdate, db: Db, auth: Auth
) -> LeadView:
    actor = auth[0].id
    authorize_writer(db, workspace_id, actor, OPERATORS)
    lead = db.scalar(
        select(Lead).where(Lead.workspace_id == workspace_id, Lead.id == lead_id).with_for_update()
    )
    if lead is None:
        raise HTTPException(404, "Lead not found.")
    run = db.get(WorkflowRun, (workspace_id, lead.run_id))
    if payload.owner_id is not None and payload.owner_id != lead.owner_id:
        member = db.get(Membership, (workspace_id, payload.owner_id))
        if member is None or member.role not in OPERATORS:
            raise HTTPException(422, "Choose an eligible workspace member.")
        lead.owner_id = payload.owner_id
        if run:
            audit(db, run, "lead_owner_updated", actor=actor)
    if payload.consent is not None and payload.consent != lead.consent:
        lead.consent = payload.consent
        if run:
            audit(
                db,
                run,
                "lead_consent_granted" if payload.consent else "lead_opted_out",
                actor=actor,
            )
    return LeadView.model_validate(lead)


@router.post("/leads/bulk-assign")
def bulk_assign_leads(
    workspace_id: UUID, payload: BulkAssign, db: Db, auth: Auth
) -> dict[str, int]:
    actor = auth[0].id
    authorize_writer(db, workspace_id, actor, APPROVERS)
    member = db.get(Membership, (workspace_id, payload.owner_id))
    if member is None or member.role not in OPERATORS:
        raise HTTPException(422, "Choose an eligible workspace member.")
    leads_to_update = list(
        db.scalars(
            select(Lead)
            .where(Lead.workspace_id == workspace_id, Lead.id.in_(payload.lead_ids))
            .with_for_update()
        )
    )
    for item in leads_to_update:
        if item.owner_id != payload.owner_id:
            item.owner_id = payload.owner_id
            run = db.get(WorkflowRun, (workspace_id, item.run_id))
            if run:
                audit(db, run, "lead_owner_updated", actor=actor, note="Bulk assignment")
    return {"updated": len(leads_to_update)}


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


@router.post("/lead-drafts/{run_id}/revisions", status_code=201)
def revise_draft(
    workspace_id: UUID, run_id: UUID, payload: DraftRevision, db: Db, auth: Auth
) -> ApprovalView:
    actor = auth[0].id
    authorize_writer(db, workspace_id, actor, OPERATORS)
    run = locked_run(db, workspace_id, run_id)
    if run is None or run.workflow != "lead-qualification":
        raise HTTPException(404, "Lead run not found.")
    if run.created_by != actor and workspace_scope(db, workspace_id, actor) not in APPROVERS:
        raise HTTPException(403, "Only the submitter or a workspace reviewer can edit this draft.")
    approval = load_approval(db, workspace_id, run.id)
    if (
        run.status != "waiting_approval"
        or approval is None
        or approval.status != "pending"
        or payload.approval_id != approval.id
    ):
        raise HTTPException(409, "The draft changed or review is already complete.")
    if not payload.body.strip():
        raise HTTPException(422, "Body is required.")
    snapshot = {**approval.snapshot, "subject": payload.subject, "body": payload.body}
    if snapshot == approval.snapshot:
        raise HTTPException(409, "Change the subject or body before saving a revision.")
    approval.status = "superseded"
    revision = WorkflowApproval(
        workspace_id=workspace_id,
        run_id=run.id,
        node_key=approval.node_key,
        revision=approval.revision + 1,
        edited_by=actor,
        status="pending",
        snapshot=snapshot,
        digest=snapshot_digest(snapshot),
    )
    db.add(revision)
    audit(db, run, "lead_draft_revised", actor=actor, note=f"Revision {revision.revision}")
    db.flush()
    return ApprovalView.model_validate(revision)
