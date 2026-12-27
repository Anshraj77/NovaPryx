# NovaPryx

NovaPryx is an AI-powered lead qualification and workflow automation platform designed to make business actions explainable, reviewable, and traceable.

Live application: [https://novapryx.vercel.app/](https://novapryx.vercel.app/) · Public scoring walkthrough: [https://novapryx.vercel.app/demo](https://novapryx.vercel.app/demo)

[Product specification](SPEC.md) · [Architecture and phase plan](docs/PHASE_0.md) · [API reference](docs/API.md) · [Threat model](docs/THREAT_MODEL.md) · [Troubleshooting](docs/TROUBLESHOOTING.md) · [Progress](PROGRESS.md)

## Architecture

```mermaid
flowchart LR
  Browser["Browser (Next.js on Vercel)"] -->|"/api/v1/* same-origin rewrite"| API["FastAPI API (Render)"]
  API -->|"RLS-scoped SQLAlchemy"| DB["Neon PostgreSQL + LangGraph Checkpoints"]
  API -->|"Queue jobs"| Redis["Redis TLS (Celery Broker)"]
  Worker["Celery Worker & Beat"] -->|"Resume & Outbox"| DB
  Worker -->|"Optional extraction"| AI["OpenAI / Hosted Ollama Relay"]
  Worker -->|"Approved & Consented Only"| Delivery["Slack / SMTP"]
```

## Key Capabilities

- **Workspace Overview & Analytics:** Real-time KPI cards, lead qualification distribution, provider & integration health indicators, pending approval notification center, and recent audit activity.
- **Lead Qualification Pipeline:** Manual intake, CSV import (up to 100 rows) & formula-safe export, HMAC-signed webhook intake, email deduplication, deterministic 0–100 scoring (`Fit 40 + Budget 25 + Timing 20 + Specificity 15`), explainable score breakdown, bulk assignment, and consent management.
- **Durable Workflow Engine:** Versioned JSON workflows (`lead-qualification`, `workspace-note`) backed by LangGraph PostgreSQL checkpoints, Celery worker recovery, second-person approval bound to SHA-256 snapshot digests, draft revisions, retry/cancel controls, and idempotent outbox reconciliation.
- **AI Providers & Assistant:** Encrypted write-only OpenAI credentials (Fernet), local/hosted Ollama integration, SSE streaming with fallback, token/latency/cost tracing, and a prompt-injection-guarded NovaPryx AI Assistant.
- **Security & Isolation:** Argon2id passwords, `HttpOnly`/`Secure`/`__Host-` session cookies, CSRF validation, auth rate limiting, SSRF origin restrictions, and dual-layer tenant isolation (server-side RBAC + PostgreSQL Row-Level Security).

## Run locally

1. Install Docker Desktop with the Compose plugin. Copy `.env.example` to `.env`, then fill the three password fields with distinct random values. The local configuration binds the browser and database ports to loopback.
2. Start the services and apply migrations.

   ```sh
   docker compose up -d --build --wait
   ```

3. Create your administrator and workspace. Enter a new password when prompted.

   ```sh
   docker compose exec api python -m novapryx.bootstrap --email you@example.org --workspace "My workspace"
   ```

4. Open [NovaPryx locally](http://localhost:3000). Sign in to see the Team list. Admins can create a single-use invitation link and share it with a teammate. Each invite expires after 48 hours. An existing account uses its current password when accepting.

Open the app through the configured `localhost` URL so the request origin matches. `docker compose logs postgres migrate api web` shows startup errors. Changing database role passwords in `.env` after initial startup requires rotating the database passwords too. `docker compose down` stops the services and keeps the database volume.

Local Compose explicitly opts into HTTP cookies. Use an HTTPS browser origin with `NOVAPRYX_LOCAL_HTTP` unset on a hosted installation so cookies carry Secure and HttpOnly flags and the `__Host-` prefix. The API gets the runtime database credentials. Alembic uses a separate schema owner.

## Deploy to a host

The [deployment guide](docs/DEPLOYMENT.md) covers Vercel, Render, FastAPI and Celery, Neon PostgreSQL, Redis, and the hosted smoke test. The public `/demo` route lets visitors try scoring synthetic leads without an account or model credentials. Sign in to exercise persisted workflows and approvals.

## Resolve support cases

The **Support** dashboard tracks live cases separately from sample data. Managers or Admins can load 100 synthetic cases once per workspace. Use the status tiles, source selector and search box to explore them. The assistant returns approved guidance for familiar requests. A teammate records the outcome, and a different Manager or Admin reviews sensitive or uncertain live cases.

To try model-assisted classification locally, run `ollama pull smollm2:135m-instruct-q4_0` and enable Ollama under **Providers**. When submitting a case as an Admin, choose Ollama and the model name. OpenAI is also supported when configured. Case classification limits the model reply to 32 tokens and requires matching evidence in the case. The hosted dashboard uses playbooks when a model provider is unavailable.

## Configure model providers

For Docker Desktop, add `NOVAPRYX_OLLAMA_ORIGIN=http://host.docker.internal:11434` to `.env` and run `docker compose up -d --build --wait`. Run Ollama on the host with a model installed. The API also accepts `http://127.0.0.1:11434` when it runs directly on the host. Use the workspace **Providers** screen to enable Ollama, test the connection, discover models and run a streamed prompt. A cloud backend needs separately approved network access to a model service.

For OpenAI, generate a deployment key by running `uv run --locked python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"` from `backend`. Keep it in `.env` as `NOVAPRYX_CREDENTIAL_KEY`. Restart the API and enter the API key through **Providers** as a workspace Admin. Hosted token prices can be entered there to enable estimated cost. The trace only contains model and configuration identifiers, usage, timing and outcome.

When both providers have passed discovery, a stream test can explicitly select a fallback model. Fallback sends the prompt to the selected provider only after an unavailable or timed-out primary attempt that emitted no text.

## Run an approval workflow

In **Workflows**, an Admin, Manager or Operator can submit a workspace note. A different Manager or Admin reviews the exact text and approves or rejects it. Approved text is published to the run’s audit timeline. The execution list and details refresh as the worker progresses.

Compose starts Redis, a Celery worker and Celery Beat. The worker reads the immutable workflow version and runs LangGraph. Checkpoints save the pause, and PostgreSQL keeps work scheduled until a worker can process it. A stopped worker can resume the same run on startup. Check worker state with `docker compose logs worker beat`.

## Qualify leads and approve a follow-up

Open **Leads** to queue a lead or paste a CSV with `name,email,company` headers. Optional CSV fields are `consent,budget,timing,fit,specificity,notes`. Import up to 100 rows per request. A workspace keeps the existing record and consent when the same email arrives again. Managers or Admins can assign new leads to a default owner in **Lead settings**. Intake falls back to the submitter if the default owner is unavailable. The score board groups the current page of matching leads. The funnel counts all workspace leads. **Open execution** shows the exact follow-up preview and delivery trail.

On a pending lead execution, **Edit follow-up draft** lets the submitter or a Manager or Admin change the subject and message. Saving preserves the previous revision and requests approval for the new text. A reviewer who neither submitted the run nor edited the current revision must approve it.

The first scoring rules use confirmed fit (40), budget (25), timing (20), and specific requirements (15). Optional `NOVAPRYX_LEAD_MODEL` and `NOVAPRYX_LEAD_PROVIDER` settings enable structured extraction of exact quotes from the lead notes through the configured workspace provider. Quotes appear in the audit trail. The submitted evidence determines the score. Accepted email displays a follow-up date three days later while consent remains on record.

The signed intake endpoint is `POST /api/v1/workspaces/{workspace_id}/leads/webhook`. Configure `NOVAPRYX_LEAD_WEBHOOK_WORKSPACE`, `NOVAPRYX_LEAD_WEBHOOK_OWNER` and `NOVAPRYX_LEAD_WEBHOOK_SECRET` for a single workspace. Send a JSON envelope containing the original JSON string `payload`, epoch seconds `timestamp` and lowercase hex `signature`. Sign the UTF-8 string `workspace_id.timestamp.payload` with HMAC-SHA256. Signatures are valid for five minutes.

Set `NOVAPRYX_DELIVERY_WORKSPACE` to the authorized workspace ID and configure its Slack channel ID and bot token, SMTP host, sender and optional credentials using `.env.example`. Restart Compose after changes. Admins can disable Slack or email from **Lead settings**. SMTP uses TLS on port 465 by default. Missing configuration produces a blocked delivery in the timeline. Both channels require separate human approval and current consent. A reviewer can record the outcome of an uncertain send with provider evidence in **Workflows**. That action records the result in the audit timeline.

## Development checks

Use **Leads** to search by name, company, or email, filter by qualification and workflow state, and export the matching workspace records. Date filters use UTC. The score board shows the current page of filtered leads. **Workflows** includes live status counts and recent audit events with links to execution details.

The backend uses Python 3.12 and uv. The frontend uses Node 22 and npm. Start PostgreSQL from Compose first. Set `NOVAPRYX_API_PASSWORD` and `NOVAPRYX_MIGRATOR_PASSWORD` in the shell from the matching `.env` values. The default host database port is `55432`.

```sh
cd backend
uv sync --locked
uv run --locked ruff check .
uv run --locked ruff format --check .
uv run --locked mypy novapryx migrations
uv run --locked alembic upgrade head
uv run --locked alembic check
uv run --locked pytest
uv build
```

Tests create workspace and user fixtures. Use a disposable local database for these checks.

```sh
cd web
npm ci
npm run lint
npm test
npm run typecheck
npm run build
```

The browser uses a fixed same-origin Next.js rewrite to reach FastAPI. FastAPI authenticates the session, checks the actor’s membership and role, and then sets the workspace ID for the PostgreSQL transaction. PostgreSQL policies enforce that scope. See [the access dependencies](backend/novapryx/access.py), [the identity router](backend/novapryx/main.py) and [the provider router](backend/novapryx/providers/routes.py) for the request paths.

To exercise Ollama outside the mocked adapter tests, set `NOVAPRYX_OLLAMA_ORIGIN=http://127.0.0.1:11434` and `NOVAPRYX_LIVE_OLLAMA_MODEL` to an installed model, then run `uv run --locked pytest -q -s tests/test_provider_live.py` against a disposable database.
