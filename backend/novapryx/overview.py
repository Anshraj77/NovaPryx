from datetime import datetime
from decimal import Decimal
from os import environ
from uuid import UUID

from fastapi import APIRouter, Request
from pydantic import BaseModel
from sqlalchemy import case, func, select

from novapryx.access import Auth, Db, settings_for, workspace_scope
from novapryx.models import (
    Lead,
    LeadSettings,
    ProviderAttempt,
    SupportCase,
    WorkflowApproval,
    WorkflowAuditEvent,
    WorkflowRun,
)
from novapryx.providers.contracts import Kind
from novapryx.providers.service import ProviderState, state
from novapryx.workflows.lead_actions import delivery_authorized

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}", tags=["overview"])


class LeadSummary(BaseModel):
    total: int
    hot: int
    warm: int
    cold: int
    unscored: int
    consented: int
    avg_score: float | None


class AiUsageSummary(BaseModel):
    total_calls: int
    succeeded_calls: int
    failed_calls: int
    avg_latency_ms: int | None
    total_input_tokens: int
    total_output_tokens: int
    total_cost_usd: Decimal


class SupportSummary(BaseModel):
    live_open: int
    live_resolved: int
    sample_total: int


class IntegrationHealth(BaseModel):
    delivery_authorized: bool
    slack_enabled: bool
    email_enabled: bool
    slack_configured: bool
    smtp_configured: bool
    webhook_configured: bool


class PendingApprovalItem(BaseModel):
    approval_id: UUID
    run_id: UUID
    workflow: str
    revision: int
    created_at: datetime
    lead_name: str | None = None
    lead_company: str | None = None


class ActivityItem(BaseModel):
    id: UUID
    run_id: UUID
    event: str
    note: str | None
    created_at: datetime


class WorkspaceOverview(BaseModel):
    leads: LeadSummary
    workflows: dict[str, int]
    pending_approvals: list[PendingApprovalItem]
    recent_activity: list[ActivityItem]
    providers: list[ProviderState]
    ai_usage: AiUsageSummary
    integrations: IntegrationHealth
    support: SupportSummary


@router.get("/overview")
def workspace_overview(
    workspace_id: UUID, request: Request, db: Db, auth: Auth
) -> WorkspaceOverview:
    workspace_scope(db, workspace_id, auth[0].id)
    settings = settings_for(request)

    lead_row = db.execute(
        select(
            func.count(Lead.id),
            func.count(Lead.id).filter(Lead.score >= 75),
            func.count(Lead.id).filter(Lead.score.between(50, 74)),
            func.count(Lead.id).filter(Lead.score < 50),
            func.count(Lead.id).filter(Lead.score.is_(None)),
            func.count(Lead.id).filter(Lead.consent.is_(True)),
            func.avg(Lead.score),
        ).where(Lead.workspace_id == workspace_id)
    ).one()
    leads = LeadSummary(
        total=lead_row[0],
        hot=lead_row[1],
        warm=lead_row[2],
        cold=lead_row[3],
        unscored=lead_row[4],
        consented=lead_row[5],
        avg_score=round(float(lead_row[6]), 1) if lead_row[6] is not None else None,
    )

    workflow_counts = {
        status: count
        for status, count in db.execute(
            select(WorkflowRun.status, func.count())
            .where(WorkflowRun.workspace_id == workspace_id)
            .group_by(WorkflowRun.status)
        )
    }

    pending_rows = db.execute(
        select(
            WorkflowApproval.id,
            WorkflowApproval.run_id,
            WorkflowRun.workflow,
            WorkflowApproval.revision,
            WorkflowRun.created_at,
            Lead.name,
            Lead.company,
        )
        .join(
            WorkflowRun,
            (WorkflowRun.workspace_id == WorkflowApproval.workspace_id)
            & (WorkflowRun.id == WorkflowApproval.run_id),
        )
        .outerjoin(
            Lead,
            (Lead.workspace_id == WorkflowRun.workspace_id) & (Lead.run_id == WorkflowRun.id),
        )
        .where(
            WorkflowApproval.workspace_id == workspace_id,
            WorkflowApproval.status == "pending",
        )
        .order_by(WorkflowRun.created_at.desc())
        .limit(10)
    )
    pending_approvals = [
        PendingApprovalItem(
            approval_id=row[0],
            run_id=row[1],
            workflow=row[2],
            revision=row[3],
            created_at=row[4],
            lead_name=row[5],
            lead_company=row[6],
        )
        for row in pending_rows
    ]

    activity_rows = db.scalars(
        select(WorkflowAuditEvent)
        .where(WorkflowAuditEvent.workspace_id == workspace_id)
        .order_by(WorkflowAuditEvent.created_at.desc(), WorkflowAuditEvent.id.desc())
        .limit(15)
    )
    recent_activity = [
        ActivityItem(
            id=item.id,
            run_id=item.run_id,
            event=item.event,
            note=item.note,
            created_at=item.created_at,
        )
        for item in activity_rows
    ]

    kinds: tuple[Kind, ...] = ("ollama", "openai")
    providers = [state(db, workspace_id, kind, settings) for kind in kinds]

    usage_row = db.execute(
        select(
            func.count(ProviderAttempt.id),
            func.count(ProviderAttempt.id).filter(ProviderAttempt.status == "succeeded"),
            func.count(ProviderAttempt.id).filter(ProviderAttempt.status != "succeeded"),
            func.avg(ProviderAttempt.latency_ms),
            func.coalesce(func.sum(ProviderAttempt.input_tokens), 0),
            func.coalesce(func.sum(ProviderAttempt.output_tokens), 0),
            func.coalesce(func.sum(ProviderAttempt.estimated_cost_usd), Decimal(0)),
        ).where(ProviderAttempt.workspace_id == workspace_id)
    ).one()
    ai_usage = AiUsageSummary(
        total_calls=usage_row[0],
        succeeded_calls=usage_row[1],
        failed_calls=usage_row[2],
        avg_latency_ms=int(round(float(usage_row[3]))) if usage_row[3] is not None else None,
        total_input_tokens=int(usage_row[4]),
        total_output_tokens=int(usage_row[5]),
        total_cost_usd=Decimal(usage_row[6]),
    )

    lead_cfg = db.get(LeadSettings, workspace_id)
    integrations = IntegrationHealth(
        delivery_authorized=delivery_authorized(workspace_id),
        slack_enabled=lead_cfg.slack_enabled if lead_cfg else True,
        email_enabled=lead_cfg.email_enabled if lead_cfg else True,
        slack_configured=bool(
            environ.get("NOVAPRYX_SLACK_TOKEN") and environ.get("NOVAPRYX_SLACK_CHANNEL")
        ),
        smtp_configured=bool(
            environ.get("NOVAPRYX_SMTP_HOST") and environ.get("NOVAPRYX_SMTP_FROM")
        ),
        webhook_configured=bool(
            environ.get("NOVAPRYX_LEAD_WEBHOOK_SECRET")
            and str(workspace_id) == environ.get("NOVAPRYX_LEAD_WEBHOOK_WORKSPACE")
        ),
    )

    support_row = db.execute(
        select(
            func.sum(
                case(
                    (
                        (SupportCase.source == "live") & (SupportCase.status != "resolved"),
                        1,
                    ),
                    else_=0,
                )
            ),
            func.sum(
                case(
                    (
                        (SupportCase.source == "live") & (SupportCase.status == "resolved"),
                        1,
                    ),
                    else_=0,
                )
            ),
            func.sum(case((SupportCase.source == "sample", 1), else_=0)),
        ).where(SupportCase.workspace_id == workspace_id)
    ).one()
    support = SupportSummary(
        live_open=int(support_row[0] or 0),
        live_resolved=int(support_row[1] or 0),
        sample_total=int(support_row[2] or 0),
    )

    return WorkspaceOverview(
        leads=leads,
        workflows=workflow_counts,
        pending_approvals=pending_approvals,
        recent_activity=recent_activity,
        providers=providers,
        ai_usage=ai_usage,
        integrations=integrations,
        support=support,
    )
