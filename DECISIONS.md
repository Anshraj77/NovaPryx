# NovaPryx decisions

Phase 0 established the architecture and the user approved moving to Phase 1. [Phase plan](docs/PHASE_0.md)

| Decision | Choice | Alternatives considered | Reason |
| --- | --- | --- | --- |
| Application shape | Next.js UI and one FastAPI domain application with Celery workers from the same codebase | Microservices, Next.js as the business API | One policy and data model, with independent worker capacity for model calls and delivery. |
| CRM boundary | The built-in lead record and timeline are the P0 CRM. HubSpot remains P2. | Make launch contingent on an external CRM | The full lead lifecycle works with fewer credentials and retains an explicit external integration boundary. |
| Workflow runtime | Immutable JSON versions compile to LangGraph. PostgreSQL persists checkpoints and domain state. Redis wakes Celery workers. | A separate lead orchestrator, a Redis-only queue or suspended long-lived workers | The first flow exercises the same runtime as future authored workflows. Waiting releases worker capacity and committed jobs can be recovered. |
| Database boundaries | SQLAlchemy/Alembic for domain data, tenant-aware PostgreSQL checkpointer, forced RLS and least-privilege runtime roles | API-only filtering, one shared owner role, database per tenant | RLS protects against missing tenant filters. A shared schema keeps the operational burden within the modular monolith design. |
| External effects | Transactional outbox, stable logical IDs, claim before network I/O and manual reconciliation of uncertain results | Retrying every timeout, relying on Celery delivery to prevent duplicates | A runtime retry has no proof that a remote provider rejected the prior call. Preserve evidence and prevent duplicate sends. |
| Approval policy | Separate human action by Admin or Manager against an exact immutable action snapshot. The last editor cannot approve that revision. Recheck consent at the dispatch claim. | A lead-level approval, letting model or draft author approve any later version | Scope approvals to the text and destination the reviewer saw, with explicit human accountability. |
| Qualification | Validated model extraction with pinned business weights and evidence retained per assessment | Model-generated numeric scores, silently defaulted fields | Scores can be reproduced and reviewed. Missing evidence and the reason for classification remain visible. |
| Initial integration footprint | OpenAI and local Ollama adapters, Slack bot token, SMTP and signed inbound lead webhooks | OAuth onboarding in P0, external CRM in P0, arbitrary compatible endpoints | Focus P0 on the three intake paths, explainable scoring, approval and real delivery. Use the same provider interface as the platform grows. |
| Browser live updates | Same-origin application routes and replayable SSE with cursor recovery | WebSockets, polling-only UI, separate browser session per backend | Execution updates flow from server to browser. Durable events support reconnect and say what happened during downtime. |
| Hosted setup | Vercel frontend, long-running API and Celery host, managed Redis and Neon-compatible Postgres. Select backend host in Phase 6. | Hosting workers inside frontend functions, choosing a backend before testing routing constraints | API and worker lifecycles differ. The deployment gate can validate streaming and reachability before committing to a host. |
| Evaluation scope | Lead and defensive suites in P0, knowledge fixtures drafted early and measured when P1 retrieval exists | Claim retrieval scores from a stand-in, defer all evaluation until P1 | P0 has measured extraction and classification quality. Knowledge benchmarks will measure the shipped retriever. |

## Phase 1

| Decision | Choice | Alternatives considered | Reason |
| --- | --- | --- | --- |
| Bootstrap and invitations | Create the first Admin with an interactive deployment command. Admins generate a 48-hour single-use link to share with the intended recipient. Reissuing an invite supersedes the previous link. | Open signups, send invitation email through Phase 1 infrastructure | A workspace controls membership before the delivery integration exists. A URL fragment keeps the invitation token out of ordinary URL request logs. |
| Credentials and CSRF | Argon2id passwords, opaque cookie sessions with digests in PostgreSQL and origin plus token checks for mutations. Local HTTP is limited to a loopback browser origin. | Browser storage for session tokens, cross-origin session cookies | Fixed-origin browser requests support host-only cookies, server-side revocation and a smaller request policy. |
| Tenant access | Unscoped authenticated transactions can list the actor’s own memberships. API authorization selects a tenant and sets transaction-local scope. Migration ownership stays separate from runtime grants. | Global workspace reads under a service owner, application-only filters | Database enforcement catches a missing workspace filter and pooled connections forget the previous scope. |
| Team writes | Admin-only membership changes serialize on the workspace row and protect the last Admin. | Checking the Admin count outside the write transaction | Concurrent demotions or removals cannot both pass based on stale counts. |
| Login throttling | Store attempt counters by identity and connection peer in PostgreSQL. The local reverse proxy shares its peer budget. | Introduce Redis before workflows require it, trust forwarded headers by default | Counters survive restarts and synchronize between API processes. The deployment phase can configure trusted ingress before using client IP headers. |

## Phase 2

| Decision | Choice | Alternatives considered | Reason |
| --- | --- | --- | --- |
| Network destinations | Fixed OpenAI API origin and a deployment-allowlisted Ollama origin. Both transports reject redirects and environment proxies. | Allow arbitrary model URLs in settings | Workspace input cannot direct server requests to a new host. |
| Provider operations | Native Ollama API and OpenAI Chat Completions, with normalized results and embeddings. Structured results receive server-side Pydantic validation. | Require a shared provider-specific format | Preserve native streaming semantics while giving workflow code a stable interface. |
| Credential lifecycle | Keep one encrypted current credential per workspace and provider. Publish an immutable configuration revision for each change and reference it from traces. | Store secrets on every immutable version | Rotation and disconnect remove the older ciphertext from the current table. Traces refer to configuration metadata. |
| Streaming and fallback | Send bounded SSE test responses. Reserve attempts and persist metadata. Fallback requires an explicit secondary model and runs before any text has been emitted. | Automatically restart streams on another provider | Avoid mixing outputs or transferring data to a provider the operator did not select. |

## Phase 3

| Decision | Choice | Alternatives considered | Reason |
| --- | --- | --- | --- |
| Workflow persistence | Compile immutable JSON into LangGraph and use PostgreSQL checkpoints. The saver sets tenant context for each cursor transaction under RLS. | Serialize checkpoints into the broker, hold workers open while waiting | Review can outlive a process, and checkpoint reads and writes stay scoped to the workspace. |
| Worker recovery | Celery Beat schedules bounded wakeups for durable PostgreSQL job rows. The scheduler function returns routing IDs. A per-run database lock serializes graph execution. | Use Celery messages as the only record of work | Missed and duplicated wakeups can be recovered from the durable job record. |
| First approved action | Publish a workspace note to the run audit timeline. Approval records the exact payload digest and must come from a different Manager or Admin. | Start the engine with external sends | The first action exercises real approval, recovery and idempotency without needing delivery credentials. |
| Outbox handoff | Enqueue the approved snapshot once per run and action key. Commit the audit publication and successful action in the same transaction. | Call an adapter directly from the approval node | A graph replay cannot duplicate the note. External acceptance and uncertain delivery handling are part of the lead integration phase. |

## Phase 4

| Decision | Choice | Reason |
| --- | --- | --- |
| Lead deduplication | One normalized email per workspace across form, CSV and webhook intake. | Duplicate submissions keep the original consent, owner and run. |
| Qualification and ownership | Fixed first-version scoring weights and the submitting operator or configured webhook owner. Optional provider extraction records matching quotes. | Qualification remains explainable and usable with local data. |
| Integration configuration | Deployment-configured Slack channel and SMTP server, plus one signed webhook workspace. | The application sends to explicitly configured destinations and exposes delivery evidence in the run. |
| Uncertain delivery | Commit the claim before network I/O. Preserve uncertainty on replay, with Manager or Admin reconciliation supported by evidence. | An interrupted send does not generate a second dispatch. |
