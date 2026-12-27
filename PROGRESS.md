# NovaPryx progress

## Phase 0

**Gate:** Approved to begin Phase 1.

- Saved the master build prompt as [SPEC.md](SPEC.md).
- Drafted the [Phase 0 plan](docs/PHASE_0.md) with the architecture diagram, lead flow, data model, API outline, role matrix, risks, cuts and release gates.
- Recorded the proposed [decisions](DECISIONS.md) and initial [threat model](docs/THREAT_MODEL.md).

### Feature verification

| Feature or requirement | Status |
| --- | --- |
| Docker Compose and CI, authentication, workspaces, roles and row-level isolation | **Not verified** |
| OpenAI and Ollama, streaming, model capabilities, fallback and usage traces | **Not verified** |
| Versioned workflows, PostgreSQL checkpoints, worker restart recovery, outbox and approvals | **Not verified** |
| Form, webhook and CSV intake, deduplication, AI extraction and deterministic scoring | **Not verified** |
| Built-in CRM, leads UI, assignment, Slack, SMTP, consent and follow-up tracking | **Not verified** |
| Approval inbox, execution viewer, audit log, user experience and screenshots | **Not verified** |
| Evaluation metrics, provider comparison and security controls | **Not verified** |
| Clean-clone setup, hosted demo, deploy docs and portfolio deliverables | **Not verified** |
| P1 platform features and P2 extensions | **Not verified** |

### Checks

- `rg --files --hidden` listed exactly the five Markdown deliverables.
- `python -` ran an inline documentation check and exited `0`. It confirmed the spec matches the original attachment byte for byte, 11 local links resolve, Markdown fences are balanced and all Phase 0 sections are present.
- `node --input-type=module` ran an inline check using `mermaid@11.12.2` and `jsdom@26.1.0` installed outside the workspace. It exited `0` with `PASS: Mermaid architecture diagram parsed (flowchart-v2)`.

Phase 0 is documentation-only. Application lint, type checks, migrations, tests and builds are **Not verified** because Phase 1 introduces those commands.

## Phase 1

**Gate:** Passed. The authorization matrix and two-workspace isolation checks passed against PostgreSQL.

- Initialized Git and added locked Python and Node toolchains, database provisioning, Alembic migrations, local Compose and a GitHub Actions workflow.
- Added login, session revocation, CSRF validation, throttling, Admin bootstrap, workspace creation, invite acceptance, role changes and member removal.
- Added the sign-in and Team UI and documented the local startup sequence in the [README](README.md).

### Checks

- `uv run --locked ruff check .` and `uv run --locked ruff format --check .` passed.
- `uv run --locked mypy novapryx migrations` passed across 9 files.
- `uv run --locked alembic upgrade head` applied the initial migration on PostgreSQL 17.12. `uv run --locked alembic check` reported no new upgrade operations.
- `uv run --locked pytest -q` passed all 10 tests using PostgreSQL and the non-owner runtime role. Coverage includes CSRF, session rotation and revocation, expiration, rate limits, invitation reuse and replacement, workspace isolation, role enforcement and concurrent Admin removal.
- `uv build` created the source distribution and wheel.
- `npm run lint`, `npm run typecheck` and `npm run build` passed.
- `npm audit --audit-level=high` reported zero vulnerabilities after the PostCSS update.
- `docker compose config --quiet` and `docker compose --progress plain up -d --build --wait` exited `0`. PostgreSQL, the API and the web container became healthy. The migration container exited `0` and the web-to-API request returned HTTP 200.
- `python -m novapryx.bootstrap` created an administrator and workspace in the isolated PostgreSQL test instance through its interactive prompt.
- `node "$env:TEMP/novapryx-browser-check/smoke.cjs"` passed the Chrome test with disposable database fixtures. The test covered sign-in, workspace creation, invitation acceptance, role changes, revocation, sign-out and no horizontal page overflow at 390px.

### Feature verification

| Feature | Status |
| --- | --- |
| Local Compose build, migration, health checks and web-to-API routing | **Verified live** |
| Session cookies, CSRF, throttling, workspace membership, team roles and PostgreSQL isolation | **Verified live** against local PostgreSQL |
| Interactive Admin bootstrap, team UI and invitation acceptance | **Verified live** with a disposable test database and Chrome |
| GitHub Actions workflow | **Verified live** on the [Phase 1 baseline](https://github.com/Anshraj77/NovaPryx/actions/runs/51126511687) |
| Hosted HTTPS behavior | **Not verified** |

## Phase 2

**Gate:** A real streamed Ollama response completed, and its trace was read back from PostgreSQL.

- Added Ollama and OpenAI adapters for model discovery, text chat, structured results, tool proposals and embeddings. The provider screen supports connection checks and bounded SSE text tests.
- Added versioned settings, encrypted write-only OpenAI credentials, explicit fallback and PostgreSQL attempt traces with latency and usage.
- Created the [private GitHub repository](https://github.com/Anshraj77/NovaPryx) and pushed the Phase 1 foundation before developing Phase 2.

| Feature | Status |
| --- | --- |
| Local Ollama model discovery, live connection check, streamed text and persisted attempt trace | **Verified live** with `llama3.2:3b` |
| Credential encryption and masking, OpenAI structured output, explicit fallback and trace isolation | **Verified with mocks** for the upstream provider, using PostgreSQL for persistence |
| Hosted OpenAI response, live embedding and tool proposal calls | **Not verified** |

`uv run --locked alembic upgrade head` applied the provider migration, and `uv run --locked alembic check` found no schema drift. `uv run --locked pytest -q -s` passed 14 tests with `NOVAPRYX_LIVE_OLLAMA_MODEL=llama3.2:3b`. That live request recorded 32 input tokens, 2 output tokens and 53,297 ms end-to-end latency. It was one request on the local machine. Ollama cost was unavailable.

Ruff, mypy, `uv build`, and frontend lint, type checks and production build passed. The provider commit is [5edbfb8](https://github.com/Anshraj77/NovaPryx/commit/5edbfb8), and [GitHub Actions passed](https://github.com/Anshraj77/NovaPryx/actions/runs/51142252772).

## Phase 3

**Gate passed.** A live workflow resumed after its Celery worker restarted and published exactly one audit note.

- Added an immutable JSON workflow, a PostgreSQL-backed LangGraph checkpointer, Celery and Redis, approval review in the run detail, and an outbox for publishing an approved note to the audit timeline.
- The Admin or Manager reviewing the request must differ from the author. Each decision binds to the exact note shown. The database commits note publication and the outbox result together.
- `uv run --locked alembic upgrade head` applied the workflow migration, and `uv run --locked alembic check` found no schema drift.
- `uv run --locked pytest -q` passed 15 tests. The two opt-in checks for live Ollama and the Compose worker restart were skipped in that run. The suite verified checkpoint isolation, self-approval denial, a mismatched snapshot digest, rejection, and exactly one publication after replay.
- `uv run --locked pytest -q -s --tb=line tests/test_workflow_restart.py` passed in the isolated Compose project. The test stopped the worker while the run awaited approval, recorded approval while the worker was offline, and verified that the restarted worker completed the same run with one publication. **Verified live.**
- Backend lint, formatting, mypy and `uv build` passed. Frontend lint, type checks and production build passed.

The built-in note workflow uses an internal transaction. Slack and SMTP delivery, external timeout reconciliation and the lead flow are **Not verified** and belong to Phase 4.

## Phase 4

Implemented the initial lead workflow using the existing versioned graph, checkpoint, approval and outbox engine. Form, bounded CSV import and signed webhook share tenant-scoped deduplication. The Leads screen shows the score and factor breakdown, consent, and the execution link. The execution exposes the exact follow-up preview, provider outcomes, and evidence-based reconciliation. A claimed delivery with an uncertain outcome is held for review.

The first release uses fixed scoring rules, submits or assigns intake to the operator or configured webhook owner, and binds delivery to a deployment-configured workspace. Optional structured extraction records verbatim evidence using an existing workspace provider. Acknowledged SMTP handoff is labeled **Accepted by SMTP**. The next follow-up date defaults to three days after acceptance.

- **Verified live locally** — Browser intake, score, distinct reviewer approval, blocked delivery without credentials, and a narrow viewport on the Compose stack. The real SMTP adapter also completed a TLS handoff to a controlled local server.
- **Verified with mocks** — Slack outcomes and the complete approval-to-delivery path with PostgreSQL, including opt-out, interrupted delivery, replay without a duplicate attempt, and manual reconciliation.
- **Not verified** — Live Slack delivery and the optional lead-specific model extraction against a live model. Real Slack delivery needs a configured test workspace channel and bot token.

On a fresh PostgreSQL database, `uv run --locked pytest -q --tb=line` passed 20 tests with two opt-in checks skipped. Alembic found no schema drift. Ruff, mypy, frontend lint and type checks, and both production builds passed.

The lead board, funnel, default assignment, and workspace delivery toggles are implemented. Draft edits now create immutable revisions, invalidate the previous pending approval, and require a reviewer who neither submitted the run nor edited the current draft. PostgreSQL tests cover stale approval rejection, revised content at dispatch, the assignment and funnel counts, and a disabled email channel. Destination credentials remain deployment-managed.

The full Phase 4 gate remains open for live Slack delivery. A configured test channel and bot token are required for that check.

After the controls were added, the PostgreSQL suite passed 21 tests with two opt-in checks skipped. The targeted lead, workflow and SMTP suite passed eight tests after sharing the score bands between the API and the evaluator. Migration, lint, type and build checks passed.

The browser smoke check passed the score board, funnel, draft revision and mobile approval of the revised draft.

## Phase 5

The first evaluation slice runs without model calls. It measures the production scoring rules, classification bands and quote-grounding checks using versioned synthetic fixtures. CI fails if these offline expectations regress. Live provider comparison and retrieval metrics remain open. [Evaluation guide](docs/EVALS.md)

## Phase 6

Started deployment preparation. The Vercel build requires an HTTPS API origin, and the API, migrations and workflow checkpointer can use explicit PostgreSQL TLS settings. The [deployment guide](docs/DEPLOYMENT.md) records the service commands, roles, environment and smoke test.

The Vercel frontend project is linked to the GitHub repository. The live demo gate still needs a host for the API, worker and Beat, hosted PostgreSQL and Redis, and verification of the seeded approval flow. The reset workflow, deployment spend limits and portfolio deliverables remain open.

The hosted Compose configuration passed a local smoke test with disposable TLS PostgreSQL and Redis services. The migration job completed, the API passed readiness and served OpenAPI, the login CSRF cookie carried the Secure flag, and Beat dispatched a sweep that the worker completed. The public hostname, frontend connection and hosted approval flow still need verification.

Bootstrap can now seed a disposable demo workspace with delivery disabled. A PostgreSQL smoke test processed both synthetic leads through the production scorer (100 and 0) and verified that the hot lead reached the review queue.

Created a dedicated NovaPryx project on Neon Free, applied migrations through `0006_lead_settings`, verified a certificate-checked login with the non-owner runtime role, and checked database CRUD with a disposable record. The free Render Blueprint uses a single API, worker and Beat instance, which pauses while Render sleeps. A separate always-on deployment is required for uninterrupted scheduling. The public `/demo` scoring walkthrough uses synthetic data and requires no account or provider key. The public API, managed Redis and Vercel release still need hosting access and a deployed smoke test.

## Support cases

Deployed the Support dashboard and applied the tenant-scoped case migration. The live Vercel-to-Render API loaded 100 labeled synthetic examples, and a second request added zero duplicates. The workspace contains 30 examples with guidance, 40 for review and 30 with sample resolutions. Focused PostgreSQL tests verified case submission, workspace isolation and resolution permissions. The compact Ollama model confirmed a playbook through the authenticated relay locally in nine output tokens.
