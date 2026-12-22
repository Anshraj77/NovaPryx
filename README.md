# NovaPryx

NovaPryx is an AI operations platform designed to make business actions explainable, reviewable and traceable. The current release covers sign-in, workspace creation, team roles, invitation links and database-enforced tenant isolation.

[Product specification](SPEC.md) · [Architecture and phase plan](docs/PHASE_0.md) · [Threat model](docs/THREAT_MODEL.md) · [Progress](PROGRESS.md)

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

## Development checks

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
npm run typecheck
npm run build
```

In Phase 1, the browser uses a fixed same-origin Next.js rewrite to reach FastAPI. FastAPI authenticates the session, checks the actor’s membership and role, and then sets the workspace ID for the PostgreSQL transaction. PostgreSQL policies enforce that scope on workspaces, memberships and invitations. See [the identity router](backend/novapryx/main.py) and [the initial migration](backend/migrations/versions/0001_identity.py) for the request path.
