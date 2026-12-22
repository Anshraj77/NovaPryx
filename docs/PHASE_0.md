# NovaPryx Phase 0

**Status:** Approved to begin Phase 1. [Product specification](../SPEC.md) · [Decisions](../DECISIONS.md) · [Progress](../PROGRESS.md) · [Threat model](THREAT_MODEL.md)

## What the first release delivers

A sales operator can submit a lead through a form, signed webhook or CSV import. NovaPryx qualifies the lead, explains its score, updates its built-in CRM and assigns a representative. A configured Slack channel receives a notification. An authorized person reviews the exact follow-up email before it can be sent. The lead timeline shows the handoff and next follow-up date. The execution trace and audit log let a reviewer reconstruct how the system reached that result.

P0 uses one built-in workflow template. Its published JSON goes through the same validator, compiler and runtime the P1 visual builder will use. OpenAI and Ollama, the approval inbox, execution viewer, audit log, and tenant isolation are part of P0.

## Architecture

```mermaid
flowchart LR
    B["Browser"] --> W["Next.js · UI and same-origin routing"]
    W --> A["FastAPI · sessions, roles, domain API and SSE"]
    I["Signed lead webhook"] --> A
    A --> P[("PostgreSQL · CRM, workflow versions, checkpoints, approvals, jobs, outbox")]
    A -. "best-effort job wake-up" .-> Q[("Redis · Celery broker")]
    T["Celery Beat · job and outbox recovery"] --> Q
    Q --> C["Celery workers · LangGraph and delivery adapters"]
    C --> P
    C --> M["OpenAI or Ollama"]
    C --> S["Slack"]
    C --> E["SMTP"]
```

- **Next.js** is the React application and handles page routing and rendering. A fixed-origin route forwards browser API requests to FastAPI so they can use the same session cookie. FastAPI owns authorization and business rules. Test CSV body limits and authenticated SSE buffering, timeouts and reconnects on the chosen deployment route before launch. [Next.js backend-for-frontend guide](https://nextjs.org/docs/app/guides/backend-for-frontend) · [FastAPI first steps](https://fastapi.tiangolo.com/tutorial/first-steps/) · [Vercel Functions limits](https://vercel.com/docs/functions/limitations)
- **LangGraph** runs the versioned graph and remembers where execution paused through a PostgreSQL checkpointer. **Celery** runs bounded pieces of work in background workers. Redis carries wake-ups and PostgreSQL stores recovery state. A pending approval releases the worker. Celery Beat revisits committed work after missed wake-ups or expired leases. [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence) · [LangGraph interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts) · [Celery task acknowledgments](https://docs.celeryq.dev/en/stable/userguide/tasks.html)
- **SSE** sends execution events from FastAPI to the browser. Events are committed before streaming and carry a monotonic per-run sequence. A reconnect uses `Last-Event-ID` or an explicit cursor. Read events in short tenant-scoped transactions, reauthorize during a long stream, and reload the execution snapshot if the requested events have aged out. [MDN guide to server-sent events](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events)
- **Deployment** starts with Docker Compose on Docker Desktop, suitable for the current Windows workspace, and GitHub Actions for CI. Phase 6 puts Next.js on Vercel and the API, worker and Beat scheduler on a backend host with managed Redis and Neon-compatible PostgreSQL. In local Compose, Ollama can run alongside the worker or on the Docker Desktop host through explicitly approved `host.docker.internal` configuration. A cloud worker needs a separately reachable approved Ollama service. The hosted demo can use OpenAI. [Docker Desktop networking](https://docs.docker.com/desktop/features/networking/) · [Neon pgvector docs](https://neon.com/docs/extensions/pgvector)

## How a lead flows

1. Validate the source and normalize the business email with a documented case-insensitive product rule that preserves plus tags and dots. Form, webhook and CSV converge on the same intake service. Store at most one lead per workspace and normalized email. Record a duplicate against the existing lead without overwriting it, starting another run or changing consent. Form retries, webhook redelivery and CSV re-import use separate request or event identities. Use a size- and row-bounded CSV import with a row-level outcome. A lead and its initial run and job commit together.
2. Publish a versioned lead graph with stable node IDs, typed node configuration, explicit edges and a workflow schema version. Pin each run to its published workflow, scoring rules, prompt and provider configuration revision. Resolve and authorize credentials at use time. The worker asks the selected model to extract required fields as structured data, with source references for each scored claim. Preserve unknown values. Reject fabricated references and surface refusals, incomplete outputs and provider errors. [OpenAI Structured Outputs](https://developers.openai.com/api/docs/guides/structured-outputs) · [Ollama structured outputs](https://docs.ollama.com/capabilities/structured-outputs)
3. Compute the integer score in code. Store the ruleset version, each factor's points and evidence, missing inputs and the classification reason. Apply the CRM update and assignment in a transaction. Use a manager-configured eligible representative order, honoring an existing owner. Raise an actionable assignment block if no eligible representative is available.
4. Write one Slack delivery intent to the outbox for the configured private channel. Show its real outcome in the trace. The email draft may proceed while a known Slack failure or uncertain receipt is visible as a separate unresolved outcome. Report an issue on the overall run until the outstanding step is resolved or acknowledged. Slack notifications contain only approved business fields and a link to the authorized lead page. [Slack message API](https://docs.slack.dev/reference/methods/chat.postMessage/)
5. Generate a plain-text follow-up from the lead record and validated evidence, leaving unverified claims out. Save a pending approval for its exact sender, recipient, subject, body, action type and integration identity or revision. The approval UI displays that snapshot. The graph pauses with an approval ID in its checkpoint. An edit creates a new immutable draft and supersedes its approval before dispatch. A decision records actor and time and wakes the same run. The worker reads and validates the committed decision from the database, then enqueues the approved email once. Rejection ends the follow-up path.
6. Dispatch rechecks the approved snapshot, recipient, recorded consent and suppression before claiming the send attempt. An opt-out committed before the dispatch claim blocks the send. An already-claimed provider handoff may have begun. Record a provider-confirmed result before updating the lead timeline. For SMTP, label the positive result **Accepted by SMTP**. The lead timeline tracks that acceptance, follow-up status and next date. [SMTP RFC 5321](https://www.rfc-editor.org/rfc/rfc5321.html#section-6.1)

### Proposed scoring defaults

| Factor | Maximum | Example rubric |
| --- | ---: | --- |
| Fit to supported use cases | 40 | Clear fit 40, partial fit 20 |
| Budget against workspace guidance | 25 | Meets guidance 25, partially meets 10 |
| Timeline | 20 | Within 30 days 20, within 90 days 10 |
| Requirements specificity | 15 | Concrete outcome and scope 15, one of the two 5 |

Unknown or unsupported evidence contributes zero and is labeled in the breakdown. Example starting bands are Hot 75–100, Warm 50–74 and Cold 0–49. **Unqualified** requires an explicit business disqualifier in the published rules, such as a prohibited use case, and displays that rule and the score. Opt-out is an outreach control independent of scoring. Scoring uses business evidence and excludes sensitive personal characteristics. Managers can publish revised weights and cutoffs with a version and audit entry.

### Recovery and side effects

- Store jobs, execution status and outbox intents in PostgreSQL. Queue messages carry work IDs and tenant routing only. A periodic sweep enumerates workspace IDs through a restricted scheduler read surface and claims work inside each workspace transaction. Jobs can be delivered twice. A run has one active graph invocation, guarded by a run lock held on a dedicated database connection across the bounded invocation. Stop scheduling work on worker or lock loss and make effect writes independently idempotent.
- Persist business transitions with their audit events and next job or outbox record in a single database transaction. The LangGraph checkpointer has its own transactions. A node replay looks up its stable step key and reuses a committed result. If a draft was saved before the graph persisted the interrupt, a replay reuses that approval. If a decision was saved while the run was still reaching its interrupt, the worker consumes it only against the matching persisted interrupt. An idempotent recovery job reconciles the two records. LangGraph restarts an interrupted node when it resumes. Keep the interrupt node free of external side effects. [LangGraph interrupt behavior](https://docs.langchain.com/oss/python/langgraph/interrupts)
- The outbox stores one action per workspace and logical delivery. Email uses a stable lead follow-up ID across workflow retries. Draft revisions can replace the queued intent only before the claim and with new approval. Claim via a conditional transaction before crossing the network. Record attempts and their outcomes separately. Retry a temporary failure only with evidence the provider did not accept the action. A post-handoff timeout, worker death mid-attempt or unclear result goes to **Needs review**, with no automatic resubmission. A Manager or Admin records evidence of acceptance or rejection. An unresolved attempt stays blocked, and a confirmed rejection can be retried after current consent and approval are checked. [Celery task retry guidance](https://docs.celeryq.dev/en/stable/userguide/tasks.html) · [SMTP timeout and duplicate risk](https://www.rfc-editor.org/rfc/rfc5321.html#section-4.5.3.2.6)
- Show waiting for approval, rejected, blocked, failed and Needs review as distinct outcomes. An acknowledged Slack issue remains visible as a delivery issue. Slack sends outside the administrator-approved channel and message template require a new authorization policy before they can be enabled.
- Prepare stable model step keys and record attempts. If a provider returns before a worker crash and the result was never committed, completing the run can require a new model call. Cap time, tokens, attempts and workspace spend. Record unknown usage as unknown and prevent any model result from causing a second external send.

## Data model

Use UUIDs for public IDs and UTC timestamps. Tenant tables carry `workspace_id` with tenant-scoped unique constraints and composite foreign keys to keep relationships inside a workspace. FastAPI checks the active membership and permission before setting transaction-local database context. Runtime roles lack ownership and `BYPASSRLS`, with table ownership and migration credentials separate. Tenant queries fail closed without context. Use `USING` and `WITH CHECK` policies with forced RLS and test the worker and API as their deployed roles. [PostgreSQL row security](https://www.postgresql.org/docs/current/ddl-rowsecurity.html) · [PostgreSQL transaction-local settings](https://www.postgresql.org/docs/current/sql-set.html)

| Records | Relationships and invariants |
| --- | --- |
| `users`, `sessions` | Global identity namespace via narrow auth access. A user has many sessions. Store password hashes and session token digests. Track expiry and revocation. |
| `workspaces`, `memberships`, `invitations` | Users belong to many workspaces through one membership per workspace. Invitations are single use and expire. Track role, workspace Demo flag and assignment settings. |
| `leads`, `lead_intakes`, `csv_imports` | Workspace email is unique. A lead has many intakes; import rows record accepted, duplicate or invalid. Unique webhook event IDs per source and form idempotency keys per tenant and operation. |
| `contact_permissions`, `scoring_rule_versions`, `lead_assessments`, `lead_activities` | Record consent source, time, opt-outs and suppression by workspace and normalized email. Assessments link the lead and run to immutable rules and factor evidence. The CRM timeline tracks assignment, status and next follow-up. |
| `provider_configs`, `provider_config_versions`, `integration_configs`, `integration_config_versions`, `credential_secrets` | Masked settings refer to encrypted credentials. Versioned non-secret configuration pins behavior. Rotation and disablement are checked at use time. Endpoint, sender or destination changes require fresh authorization for affected pending actions. Provider capabilities and pricing metadata are versioned. |
| `workflows`, `workflow_versions`, `workflow_runs`, `run_jobs` | Each workflow has many immutable published versions, each run points to one version, and each resumable job has a durable key. Use a stable tenant-scoped thread identity with a PostgreSQL checkpointer. |
| `step_results`, `run_events`, `model_attempts` | Step results are unique per logical node invocation. Run events have a monotonic sequence and redacted payload. Model attempts record selected provider, fallback, model revision, timings, tokens and cost provenance where present. |
| `follow_ups`, `follow_up_draft_versions`, `approvals` | A logical follow-up has immutable draft versions. Approval binds to one immutable action snapshot and version. An atomic state transition prevents racing approvals, edits and dispatch claims. |
| `outbox_actions`, `delivery_attempts`, `audit_events` | Unique logical delivery, with zero or more attempts. Audit rows carry actor, action, object, timestamp, decision and request/run correlation, and runtime grants allow append and authorized reads. |

The Phase 3 gate includes real isolation checks for the PostgreSQL checkpointer, including metadata, writes and blobs. Use a tenant-aware adapter that sets context at each checkpointer transaction and enforces RLS on runtime checkpoint tables. Test the pinned library's transaction behavior before adopting its implementation. Use direct database connections for run locks and any connection-scoped state. Store IDs and small control state in checkpoints, and retain redacted event data separately under an explicit retention policy. [LangGraph checkpointers](https://docs.langchain.com/oss/python/langgraph/checkpointers)

P1 adds document, version, chunk and index records. Each index pins provider, embedding model, dimension and chunker version. Build a replacement before switching the active index. Apply tenant and metadata filters to both keyword and vector retrieval, and cite stable source passage IDs. Delete chunks and embeddings with the document. [Neon pgvector docs](https://neon.com/docs/extensions/pgvector) · [Ollama embedding API](https://docs.ollama.com/api/embed)

## API outline

JSON routes use `/api/v1`. In the table, `{w}` is the workspace identifier. Mutating browser requests require a session and CSRF token. External webhook intake authenticates independently. Use stable error codes and correlation IDs, `404` for inaccessible resources, `409` for an in-scope state conflict and `429` for rate limits. Lists use cursor pagination. Reusing an idempotency key with a different request returns a conflict.

| Route group | Contract |
| --- | --- |
| `POST /auth/login`, `POST /auth/logout`, `GET /auth/session` | Login establishes the session and CSRF token. Session read exposes permitted workspace memberships. Logout revokes the session. |
| `GET/POST /workspaces`, `GET /workspaces/{w}/members`, `POST /workspaces/{w}/invitations`, `POST /auth/accept-invitation`, `PATCH /workspaces/{w}/members/{id}` | Bootstrap the first Admin through a deployment command. A single-use invitation can create a user or add an existing user to the workspace. Workspace creation grants the creator Admin rights there. Membership management is Admin-only and preserves an active Admin. |
| `GET/POST /workspaces/{w}/leads`, `GET/PATCH /workspaces/{w}/leads/{id}`, `GET /workspaces/{w}/leads/{id}/activity`, `POST /workspaces/{w}/leads/{id}/contact-permissions` | Search, filter, detail and timeline. A new accepted lead returns lead and queued run IDs. Record consent and opt-outs with provenance. |
| `POST /workspaces/{w}/lead-imports`, `GET /workspaces/{w}/lead-imports/{id}`, `POST /webhooks/lead-intake/{source_id}` | CSV returns `202` plus import status and row outcomes. Signed webhook validates source, timestamp and event identity before accepting. A repeated valid event returns the original result. |
| `GET/PUT /workspaces/{w}/providers/{kind}`, `POST /workspaces/{w}/providers/{kind}/test`, `GET /workspaces/{w}/providers/{kind}/models`, `POST /workspaces/{w}/provider-tests/stream` | Admin configuration and real provider connection test and discovery. A bounded chat test returns a stream and records model usage. Secrets are write-only. |
| `GET/PUT /workspaces/{w}/integrations/{kind}`, `POST /workspaces/{w}/integrations/{kind}/test`, `GET /workspaces/{w}/integrations/{kind}/deliveries`, `GET /workspaces/{w}/integrations/slack/channels` | Setup, channel selection, availability and delivery history. Use Connected, Disconnected, Misconfigured and Unavailable for connection state. A missing credential displays **Not configured**. SMTP connectivity and authentication are tested separately from provider acceptance. |
| `GET/POST /workspaces/{w}/scoring-rules`, `PUT /workspaces/{w}/assignment-settings` | Manager or Admin publishes a new rule version and configures eligible owners. |
| `GET /workspaces/{w}/approvals`, `GET /workspaces/{w}/approvals/{id}`, `POST /workspaces/{w}/follow-ups/{id}/drafts`, `POST /workspaces/{w}/approvals/{id}/decision` | Read pending/history and exact approval preview. Edit creates a version. Decision requires expected approval revision and an authorized human, with one durable result. |
| `GET /workspaces/{w}/executions`, `GET /workspaces/{w}/executions/{id}`, `GET /workspaces/{w}/executions/{id}/events`, `POST /workspaces/{w}/executions/{id}/retry` | Trace, redacted SSE events and constrained retry of eligible failures using stable action IDs. |
| `POST /workspaces/{w}/deliveries/{id}/reconciliation`, `GET /workspaces/{w}/audit-events`, `GET /health/live`, `GET /health/ready` | Record evidence-backed delivery decisions, show scoped audit history and report service readiness without listing secrets or tenant data. |

The provider contract supports chat, streamed chat, tool call proposals, structured output and embeddings. Model discovery and tests expose supported capabilities. P0 lead extraction requires schema support and grants no model tools. P1 tools pass through authorization and workflow policy. Fallback runs only when configured, meets the requested capability and data-sharing policy, and leaves an attempt record. Record reported latency and tokens, label priced usage as estimated cost, and keep unavailable usage or price as unknown.

### Proposed workspace roles

| Permission | Admin | Manager | Operator | Viewer |
| --- | --- | --- | --- | --- |
| Read CRM, redacted executions and non-secret integration status | Yes | Yes | Yes | Yes |
| Submit/import leads, record consent/opt-out and edit drafts | Yes | Yes | Yes | — |
| Assign owners, publish scoring, approve/reject, retry eligible runs and reconcile deliveries | Yes | Yes | — | — |
| Read audit history | Yes | Yes | — | — |
| Read approval snapshots | Yes | Yes | Own lead drafts | — |
| Manage team, provider credentials and integrations | Yes | — | — | — |

Test both permitted and denied cases for each mutation and record scope. A person who last edited a draft cannot approve that revision. Demo workspaces use separate seeded tenant data and restricted recipients and Slack destinations.

## P0 screens and design

Start with deep navy surfaces, violet selection, electric-blue focus and borders that mark hierarchy. Define tokens for color, type, spacing, focus, status and density. Establish the sidebar, table, timeline, status indicator, forms and approval preview before building pages. Ship Leads (list, Kanban and detail with follow-up timeline and funnel), Approvals, Executions, Integrations, Audit Logs, Team and Settings as their workflows become functional. Provider connection tests are part of Settings. Test keyboard focus, narrow-screen tables and forms, loading, empty, error and success states, and capture desktop and mobile screenshots in Phase 4.

## Risks and gates

| Risk | Design response and evidence required |
| --- | --- |
| Tenant context leaks into another request or is absent in a worker or checkpointer | Exercise pooled connection reuse, cross-tenant references and every runtime database role on real PostgreSQL. See [threat model](THREAT_MODEL.md). |
| A crash splits a database write, queue publish, checkpoint or provider receipt | Replay persisted work with the original action keys. Stop workers at the key boundaries and verify one logical CRM update and no repeat send. |
| Held runs break after a deployment | Pin published graph and prompt versions. Keep compatible code for active graph versions and test resume after a new build. |
| Model scores drift, or a model tries to drive an action directly | Validate schema and evidence, compute scores in code, and enforce action approval and consent in the dispatcher. Measure models on synthetic cases against labeled expected outputs. |
| Hosted stream or local model connectivity fails | Test reconnect and CSV route behavior on the deployment host. Run a real local Ollama response in Phase 2. Test OpenAI on the hosted demo when credentials are available. |
| Provider quotas or public demo abuse produce unexpected costs | Enforce workspace budgets, bounded attempts and rate limits. Restrict demo destinations. Run credentialed checks against controlled test accounts. |

| Phase | Deliverable | Gate |
| --- | --- | --- |
| 0 | Plan, architecture diagram, data model, API outline, risks and cut list | Your approval |
| 1 | Repository, Docker Compose, GitHub Actions, sessions, workspace membership and roles | Permission matrix and real PostgreSQL isolation tests pass with runtime roles |
| 2 | OpenAI/Ollama provider adapters, streamed connection test and traces | Real Ollama response recorded, with OpenAI results labeled according to evidence |
| 3 | Versioned runtime, durable jobs, approvals and delivery outbox | Pause and resume the same run after worker restart; replay neither duplicates an outbox action nor acquires an uncertain delivery |
| 4 | Complete P0 lead workflow and UI | Playwright flow passes with a distinct live check for real Slack and controlled SMTP, plus fault tests for duplicate prevention |
| 5 | Evaluation harness and defensive tests | Report generated with the lead and injection suites, real local and hosted model comparison, and explicit knowledge metric status |
| 6 | First deployment, demo controls and setup docs | Live URL and seeded Demo flow work from a clean browser, with desktop and mobile evidence |
| 7+ | P1 features one phase at a time, then P2 | Each feature has working behavior, tests and docs |

Phase 5 plans a versioned dataset of at least 50 synthetic leads, 40 knowledge questions including unanswerable cases, and 20 synthetic prompt-injection cases. One command will report extraction accuracy, macro classification F1, retrieval recall@k, citation correctness, correct refusals, injection success rate, latency and estimated cost. Record results, model IDs, prompts, ruleset and trade-offs in `docs/EVALS.md`. CI runs a small deterministic subset with real domain logic and provider fixtures. Knowledge metrics appear as **Not verified** until the P1 knowledge feature can run the suite against real retrieval.

At each phase close, run the checks the phase supports, log exact commands and results in `PROGRESS.md`, and update `DECISIONS.md`. Use **Verified live**, **Verified with mocks** and **Not verified** per feature and covered behavior. Pin dependency versions and container images as they enter the build, beginning in Phase 1. Review current official documentation for each integration before implementation.

## Cut list for the P0 release

| Defer | Release placement |
| --- | --- |
| Agent CRUD, Playground, agent templates, knowledge ingestion and cited answers, visual builder and general workflow authoring, tickets, real-record dashboard, GitHub, embeddable chat | P1 in individual phases. The P0 provider stream test and execution trace remain in scope. |
| Slack OAuth and slash commands, email OAuth, generic outbound webhooks | After the flagship flow is verified. Slack bot-token delivery, signed inbound lead webhook and SMTP stay in P0. |
| HubSpot, Google Sheets, MCP, scheduled user triggers, light theme, command palette, global search, notification center, data export, workspace deletion and advanced analytics | P2. Internal Celery Beat recovery stays in P0. |
| Optional OpenAI-compatible endpoints and QLoRA | Optional after the core platform. Compare fine-tuning to the base model on held-out data only after P1. |

Phase 6 includes the live demo, seed and reset, spend limits, allowlisted destinations, README screenshots, setup and troubleshooting, documented OpenAPI, health and structured logs. The demo script follows intake through score, approval, provider handoff and trace, then shows that untrusted input has no action authority. The final case study and three resume bullets use recorded results. The full final acceptance list remains in the product spec and spans P0 and P1.
