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
| GitHub Actions workflow and hosted HTTPS behavior | **Not verified**. CI is configured locally and this repository has no GitHub remote. |

Phase 2 adds provider adapters, streamed provider checks and traces. AI, delivery integrations and later platform features remain **Not verified**.
