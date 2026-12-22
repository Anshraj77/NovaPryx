# NovaPryx: Master Build Prompt

> **How to use:** Save this as `SPEC.md` in an empty repository. Tell your coding agent: *"Read SPEC.md and do Phase 0 only."* Then run one phase at a time, ideally in a fresh session for each.

---

## 1. Your role

Act as a senior Forward Deployed Engineer who is also a strong AI architect, full-stack engineer and product designer. You are building with me, and you are also teaching me.

**Product:** NovaPryx, "Beyond Intelligence. Into Action."
An enterprise platform where AI agents do real business work (lead qualification, customer support, IT operations, workflows) through real integrations, with human approval, full traceability and measured quality.

**What must make it stand out:** Many agent demos can call a model. NovaPryx must show that every AI action is **grounded, approved when risky, traceable, never knowingly duplicated, and evaluated**. When a feature competes with reliability, choose reliability.

## 2. About me

- Computer Science graduate (ML specialization), 2026, targeting AI Engineer roles.
- Comfortable with: Python, Flask, React, Node.js, REST APIs, Ollama. I have some experience with QLoRA, PyTorch, Docker and n8n.
- New or still learning: FastAPI, CI/CD, and production deployment. Assume Next.js, LangGraph and Celery need explaining.
- I must be able to explain every important part of this project in an interview.

## 3. Rules that always apply

1. No fake buttons, empty pages, stubbed endpoints, invented metrics or simulated external success.
2. Mocks are allowed only in automated tests. Demo data lives in a separate workspace with a visible "Demo" label.
3. A missing credential shows as "Not configured". Build the real integration anyway.
4. Never say something works unless you ran it. Show the command and its result.
5. Report every feature as **Verified live**, **Verified with mocks**, or **Not verified**.
6. Read current official documentation before using an external API or a fast-changing library. Pin dependency versions.
7. Prefer the simplest design that meets the requirement: a modular monolith plus workers, no microservices, no Kubernetes.
8. Features not yet built do not appear in the navigation.
9. Never commit secrets.

## 4. Scope, in priority order

Finish and verify each tier before starting the next. A complete P0 is worth more than a half-built P2.

### P0: Flagship flow (must be excellent)

A lead arrives by form, webhook or CSV → validate and deduplicate → AI analysis with structured output → transparent 0–100 score → Hot / Warm / Cold / Unqualified → CRM update → assign representative → Slack notification → draft follow-up → **human approval** → send email → track follow-up.

It includes: authentication, organizations, roles, the provider layer (OpenAI and Ollama), a durable workflow engine, the approval inbox, the execution trace viewer and an audit log.

### P1: Platform

- Agent management and templates
- Knowledge base with cited answers
- Visual workflow builder
- Customer support tickets
- Dashboard built from real records
- GitHub integration
- Embeddable chat widget

### P2: Breadth

HubSpot, Google Sheets, MCP, scheduled triggers, light theme, command palette, global search, notification center, data export and workspace deletion, advanced analytics.

## 5. Stack and architecture

| Layer | Choice |
|---|---|
| Frontend | Next.js, TypeScript, Tailwind, shadcn/ui, React Flow, Recharts, Framer Motion, Lucide |
| Backend | FastAPI, Pydantic, SQLAlchemy, Alembic |
| Orchestration | LangGraph with a PostgreSQL checkpointer |
| Data | PostgreSQL with pgvector (Neon compatible) |
| Jobs | Redis, Celery, Celery Beat |
| Live updates | Server-Sent Events |
| Models | OpenAI, Ollama, optional OpenAI-compatible endpoints |
| Testing | Pytest, Vitest, Playwright |
| Delivery | Docker Compose, GitHub Actions, Vercel plus a hosted backend |

Required design decisions:

- **One workflow runtime.** The visual builder, agent steps and the lead flow all run on the same engine. Workflow definitions are versioned JSON, and published versions are immutable.
- **Durable execution.** A run survives a worker restart and can pause for days awaiting approval.
- **Safe side effects.** Write external actions to an outbox with an idempotency key. If a result is uncertain (for example, a timeout after sending), mark it "Needs review" and do not retry blindly.
- **Tenant isolation in two layers.** Server-side authorization plus PostgreSQL Row-Level Security. Set tenant context per transaction, and connect with a role that cannot bypass the policies.
- **One provider interface** for chat, streaming, tool calls, structured output and embeddings. Declare each model's capabilities. Fallback happens only if configured, and is recorded in the trace.
- **Deterministic scoring.** The model extracts evidence; code computes the score from configurable weights. Each score shows its breakdown and rule version. Sensitive personal characteristics are never inputs.
- **Embedding changes require re-indexing.** Store the embedding model and dimension with each index.

## 6. Feature requirements

**Agents:** create, edit, enable, disable, test; instructions, model, temperature, token and time limits, retries; tools with per-tool permissions; knowledge bases; memory; structured output; approval rules; version history; evaluation. Templates: Customer Support, Lead Qualification, Sales Research, IT Support, Document Intelligence, Business Analyst, Workflow Automation.

**Provider settings:** key or endpoint, model discovery, connection test, streaming, latency, tokens and estimated cost. Keys are encrypted, masked and never returned to the browser.

**Workflow builder:**
- Nodes: manual, schedule, webhook, new lead and new ticket triggers; AI agent; knowledge search; condition; delay; transform; HTTP; Slack; email; GitHub issue; CRM update; approval; end.
- Actions: connect, configure, validate, save, duplicate, delete, draft, publish, run, pause, resume, cancel, retry.
- Show live node status and each node's input and output, with secrets redacted. Provide reusable templates.

**Leads and CRM:** name, company, business email, job title, industry, company size, requirements, budget, source, score, status, owner, activity, follow-up date. Searchable table, Kanban, detail timeline, conversion funnel. No bulk unsolicited email; record consent and opt-outs.

**Knowledge base:** PDF, DOCX, TXT, Markdown, CSV; background parsing and chunking; metadata filters; hybrid (keyword and vector) search; citations that open the source passage; status, re-index, delete with embedding cleanup. Say "I don't have enough evidence" when that is true.

**Support:** tickets, assignment, priority, status, conversation history, AI summary, sentiment and urgency, suggested resolution, escalation, human handoff, SLA timers, resolution analytics, embeddable widget with allowed-domain checks and rate limits.

**Integrations:** each has a setup screen, a connection test, a status (Connected, Disconnected, Misconfigured, Unavailable) and delivery logs.
- Slack: bot token or OAuth, channel selection, messages, slash commands, signature verification.
- GitHub: repositories, issues, webhooks.
- Email: SMTP, optional OAuth provider, delivery history.
- Google Sheets: import, export, sync.
- HubSpot: import and update leads.
- Webhooks: inbound and outbound, signatures, replay protection, retries.
- MCP: trusted servers only, tool discovery, permissions, logs.

**Pages:** Overview, Agents, Playground, Automations, Workflow Builder, Leads, Support, Knowledge, Integrations, Executions, Analytics, Audit Logs, Team, Settings.

**Dashboard:** agents, active automations, success rate, qualified leads, funnel, open and resolved tickets, resolution time, latency, tokens and cost, recent activity, integration health. All calculated from stored records, with time-range filters.

## 7. AI quality (treat as a core feature)

- Build a versioned evaluation set of clearly labeled synthetic data: at least 50 leads with expected fields and class, 40 knowledge questions (including unanswerable ones), and 20 prompt-injection attacks.
- Provide one command that reports extraction accuracy, classification F1, retrieval recall@k, citation correctness, correct refusals, injection success rate, latency and cost.
- Compare at least one local Ollama model with one hosted model, and record the trade-offs in `docs/EVALS.md`.
- Run a small deterministic subset in CI. Publish real results, including poor ones.
- **Stretch, only after P1:** fine-tune a small model with QLoRA for lead extraction and compare it with the base model on held-out data.

## 8. Security

- HttpOnly, Secure session cookies, CSRF protection, strong password hashing.
- Roles: Admin, Manager, Operator, Viewer, enforced on the server with a tested permission matrix.
- Encrypted credentials, rate limiting, input validation, safe file uploads, output sanitization.
- SSRF protection that checks resolved addresses and redirects. A local Ollama address is allowed only through explicit administrator configuration.
- Documents, emails, webpages and tool results are untrusted data. They can never grant permissions or approve actions.
- Approval binds to the exact action and content. If either changes, ask again.
- Never log credentials or unnecessary personal data.
- Write `docs/THREAT_MODEL.md` and a test for each main threat.

## 9. Design

A calm, information-dense product, not a marketing page. Deep navy, restrained violet and electric blue, subtle borders, consistent spacing. Define design tokens and core components before building pages. Collapsible sidebar, responsive layouts, keyboard access, visible focus, readable contrast, and loading, empty, error and success states everywhere. Animation only where it explains a change. Screenshot key screens at desktop and mobile widths and fix what looks wrong.

## 10. Phases and gates

| Phase | Deliverable | Gate |
|---|---|---|
| 0 | Plan, architecture diagram, data model, API outline, risks, cut list | I approve |
| 1 | Repo, Docker Compose, CI, authentication, organizations, roles | Isolation tests pass |
| 2 | Provider layer, streaming, traces | Real response from Ollama |
| 3 | Workflow engine, outbox, approvals | Run survives a worker restart |
| 4 | Complete P0 lead flow with UI | End-to-end test passes; no duplicate send on retry |
| 5 | Evaluation harness and security tests | Report generated |
| 6 | First deployment | Live URL works from a clean browser |
| 7+ | P1 features, one per phase, then P2 | Each has tests and docs |

At the end of each phase:

1. Run lint, type checks, migrations, tests and build, then fix failures.
2. Update `PROGRESS.md` (done, verified, pending) and `DECISIONS.md` (choice, alternatives, reason).
3. Explain what you built in plain language, with the key files and how a request flows through them.
4. Ask me three interview questions about it, and correct my answers.
5. Stop and wait.

Within a phase, work autonomously. Ask only when a decision is costly to reverse or needs my credentials.

## 11. Final acceptance

- [ ] An agent gives a real response through Ollama or OpenAI.
- [ ] A document question returns a grounded, cited answer.
- [ ] A lead is scored and the full flow runs.
- [ ] A visual workflow is created, published and executed.
- [ ] A Slack message is delivered with real credentials.
- [ ] A support ticket is created and tracked.
- [ ] A sensitive action waits for approval.
- [ ] Execution history and analytics match the database.
- [ ] One organization cannot read or change another's data.
- [ ] A fresh clone starts with documented commands, and mobile layouts work.

## 12. Portfolio deliverables

- Live demo with a seeded, resettable workspace, spending limits, and external sends restricted to test recipients.
- README with problem, architecture, screenshots, quick start and honest limitations.
- Setup, deployment and troubleshooting guides, including how Docker reaches local Ollama and why a cloud backend cannot reach it by default.
- `.env.example`, seed script, OpenAPI documentation, health checks, structured logs.
- A three-minute demo script: lead arrives → score explained → approval → message sent → trace → injection attempt blocked.
- A one-page case study framed as customer problem, solution, measured result and trade-offs.
- Three resume bullets using **only numbers that were actually measured**.

---

**Begin with Phase 0 only. Do not write application code until I approve the plan.**