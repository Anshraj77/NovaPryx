# NovaPryx API Reference

All workspace-scoped endpoints require an authenticated session cookie (`novapryx_session` or `__Host-novapryx_session`) and, for state-changing requests (`POST`, `PUT`, `PATCH`, `DELETE`), a matching `X-CSRF-Token` header and `Origin` header.

FastAPI also exposes interactive OpenAPI documentation at `/openapi.json` and `/docs`.

## Health & Tracing

- `GET /health/live` — Liveness probe (`{"status": "ok"}`).
- `GET /health/ready` — Readiness probe verifying PostgreSQL connectivity (`{"status": "ready", "database": "ok"}`).
- Every HTTP response includes an `X-Request-ID` header for structured request tracing.

## Authentication & Workspaces

- `GET /api/v1/auth/csrf` — Issues a pre-login CSRF token and cookie.
- `POST /api/v1/auth/login` — Authenticates email/password with Argon2id and rate limiting.
- `GET /api/v1/auth/session` — Returns the current user, CSRF token, and workspace memberships.
- `POST /api/v1/auth/logout` — Revokes the current session.
- `GET /api/v1/workspaces` — Lists workspaces the user belongs to.
- `POST /api/v1/workspaces` — Creates a workspace with the creator as `Admin`.
- `GET /api/v1/workspaces/{workspace_id}/members` — Paginated workspace member list.
- `POST /api/v1/workspaces/{workspace_id}/invitations` — Creates a 48-hour single-use invite (Admin).
- `POST /api/v1/auth/accept-invitation` — Accepts an invitation token.
- `PATCH /api/v1/workspaces/{workspace_id}/members/{user_id}` — Updates member role (Admin).
- `DELETE /api/v1/workspaces/{workspace_id}/members/{user_id}` — Removes a member while guarding the last Admin.

## Workspace Overview & AI Assistant

- `GET /api/v1/workspaces/{workspace_id}/overview` — Returns real-time KPIs, lead qualification distribution, workflow status counts, pending approvals, recent audit activity, provider states, AI usage metrics, integration health, and support counts.
- `POST /api/v1/workspaces/{workspace_id}/assistant/query` — Queries the NovaPryx AI Assistant (`summarize_leads`, `explain_score`, `draft_outreach`, `workflow_recommendations`, `pipeline_analytics`, `general_qa`). Enforces RBAC (Viewers cannot draft outreach), prompt-injection safeguards, and falls back to grounded workspace analytics when no AI provider is configured.

## AI Providers

- `GET /api/v1/workspaces/{workspace_id}/providers/{kind}` — Reads `ollama` or `openai` config state.
- `PUT /api/v1/workspaces/{workspace_id}/providers/{kind}` — Saves encrypted API key (Fernet), enabled flag, and token pricing (Admin).
- `POST /api/v1/workspaces/{workspace_id}/providers/{kind}/test` — Tests upstream connectivity and discovers models.
- `GET /api/v1/workspaces/{workspace_id}/providers/{kind}/models` — Lists discovered models and capabilities.
- `POST /api/v1/workspaces/{workspace_id}/provider-tests/stream` — Streams SSE chat completion with optional fallback and `provider_attempts` tracing.
- `GET /api/v1/workspaces/{workspace_id}/provider-tests/traces` — Lists recorded provider execution traces.

## Leads & Qualification

- `POST /api/v1/workspaces/{workspace_id}/leads` — Manual lead intake (Operator+).
- `POST /api/v1/workspaces/{workspace_id}/leads/import` — CSV import up to 100 rows with email deduplication (Operator+).
- `POST /api/v1/workspaces/{workspace_id}/leads/webhook` — HMAC-SHA256 signed webhook intake (`workspace_id.timestamp.payload`).
- `GET /api/v1/workspaces/{workspace_id}/lead-records` — Paginated search, band/status/owner/consent/date filters, and sorting.
- `GET /api/v1/workspaces/{workspace_id}/lead-records/export` — Formula-safe CSV export up to 10,000 matching rows.
- `GET /api/v1/workspaces/{workspace_id}/leads/{lead_id}` — Full lead detail, explainable score breakdown, and audit timeline.
- `PATCH /api/v1/workspaces/{workspace_id}/leads/{lead_id}` — Updates owner or consent status with audit logging (Operator+).
- `POST /api/v1/workspaces/{workspace_id}/leads/bulk-assign` — Bulk-assigns up to 100 leads to an eligible operator (Manager/Admin).
- `POST /api/v1/workspaces/{workspace_id}/leads/{lead_id}/opt-out` — Records email opt-out (Operator+).
- `GET /api/v1/workspaces/{workspace_id}/lead-funnel` — Workspace-wide conversion funnel counts.
- `GET/PUT /api/v1/workspaces/{workspace_id}/lead-settings/*` — Default owner assignment and Slack/email channel toggles.

## Workflows, Approvals & Reconciliation

- `GET /api/v1/workspaces/{workspace_id}/workflows` — Lists versioned workflow definitions and run counts.
- `GET /api/v1/workspaces/{workspace_id}/workflow-monitor` — Status totals and recent audit events.
- `GET /api/v1/workspaces/{workspace_id}/workflow-runs` — Lists runs (optional `?status=` filter).
- `POST /api/v1/workspaces/{workspace_id}/workflow-runs` — Submits a `workspace-note` run (Operator+).
- `GET /api/v1/workspaces/{workspace_id}/workflow-runs/{run_id}` — Run detail, pending approval, and audit timeline.
- `POST /api/v1/workspaces/{workspace_id}/workflow-runs/{run_id}/retry` — Retries a `failed` or `delivery_issue` run (Operator+).
- `POST /api/v1/workspaces/{workspace_id}/workflow-runs/{run_id}/cancel` — Cancels a `queued` or `waiting_approval` run (Operator+).
- `POST /api/v1/workspaces/{workspace_id}/workflow-approvals/{approval_id}/decision` — Second-person approval/rejection bound to the exact snapshot SHA-256 digest (Manager/Admin).
- `POST /api/v1/workspaces/{workspace_id}/lead-drafts/{run_id}/revisions` — Revises a pending follow-up draft and invalidates prior approvals.
- `POST /api/v1/workspaces/{workspace_id}/lead-deliveries/{run_id}/{kind}/reconcile` — Reconciles an uncertain `needs_review` delivery with provider evidence (Manager/Admin).

## Support Cases

- `GET /api/v1/workspaces/{workspace_id}/support/cases` — Lists live or sample support cases.
- `POST /api/v1/workspaces/{workspace_id}/support/cases` — Submits a support case with optional AI classification.
- `POST /api/v1/workspaces/{workspace_id}/support/cases/samples` — Seeds 100 synthetic sample cases once per workspace.
- `POST /api/v1/workspaces/{workspace_id}/support/cases/{case_id}/resolve` — Resolves a case (Operator+ for standard, second-person Manager/Admin for sensitive/review cases).
