# Deploy NovaPryx

Deploy the Next.js frontend on Vercel and run FastAPI, the Celery worker and Celery Beat on a container host that keeps all three processes running. Use a dedicated PostgreSQL database and a Redis service with a TLS endpoint for Celery.

## Prepare PostgreSQL

Use the provider's direct PostgreSQL hostname for migrations, API transactions and workflow checkpoints. In a new database, connect with `psql` as the database owner with role-creation privileges. Supply distinct generated values for `NOVAPRYX_API_PASSWORD` and `NOVAPRYX_MIGRATOR_PASSWORD` in the shell, then run `psql -v ON_ERROR_STOP=1 --single-transaction -f infra/postgres/roles.sql` from the repository root with the provider's connection settings. This creates both roles and grants the migrator schema-creation privileges. The migrations grant the API role access to the required objects.

Configure `NOVAPRYX_DB_HOST`, `NOVAPRYX_DB_PORT` (typically `5432`) and `NOVAPRYX_DB_NAME` on the migration job, API and worker. Set `NOVAPRYX_DB_SSLMODE=verify-full` and `NOVAPRYX_DB_SSLROOTCERT` to the path of a trusted CA bundle inside the container. Mount the provider CA when it uses a private CA. [PostgreSQL TLS documentation](https://www.postgresql.org/docs/current/libpq-ssl.html)

## Run the backend

### Free Render portfolio demo

Import the GitHub repository as a Render Blueprint. The repository's `render.yaml` selects one free Docker web service. Supply the Vercel origin, direct Neon hostname, `novapryx_api` password and Redis TLS URL through the Render environment settings. Run Alembic from an authenticated shell with the separate migration role before deploying the API. The web process listens on Render's `PORT` and health checks use `/health/ready`.

The demo web service runs FastAPI, one Celery worker and Celery Beat in the same instance. Delivery is disabled for the whole instance. Render spins down free instances when idle, so scheduled work pauses until the service wakes. PostgreSQL retains queued workflows across restarts. Use independent always-on web, worker and Beat services for production schedules. [Render Blueprint configuration](https://render.com/docs/blueprint-spec) · [Render free service limits](https://render.com/docs/free)

Use a Redis TLS endpoint that supports Celery's Redis transport, including blocking list operations. Use `rediss://` with `ssl_cert_reqs=required`. The hosted defaults use a 30-second sweep interval and a 20-second Redis poll interval. Watch the Redis command and PostgreSQL compute quotas during extended testing. [Upstash Redis with Render](https://upstash.com/docs/redis/quickstarts/render)

### Linux host with Docker Compose

For a Linux host with Docker Compose, copy `infra/hosted.env.example` to `.env.hosted`. Fill in the database and broker settings and protect the file with `chmod 600 .env.hosted`. Install a TLS reverse proxy on the host and route the API hostname to `127.0.0.1:8000` or the configured `NOVAPRYX_API_BIND_PORT`.

```sh
docker compose --env-file .env.hosted -f compose.hosted.yaml up -d --build --wait
```

The hosted Compose configuration builds the backend image and runs the migration job before starting the API and worker. The API listens on the host's loopback interface. Compose checks API readiness. To check the scheduler and worker, use `docker compose --env-file .env.hosted -f compose.hosted.yaml logs worker beat` and verify that the periodic sweep runs successfully. Add a Compose override to mount the database CA bundle on `migrate`, `api`, and `worker` if the CA is private. [Hosted Compose configuration](../compose.hosted.yaml) · [Docker Compose startup order](https://docs.docker.com/compose/how-tos/startup-order/)

### Managed container services

Build one image from the `backend` directory with the existing Dockerfile. Use the same image revision for each process and keep credentials in the host's secret store.

| Process | Command | Process-specific settings |
| --- | --- | --- |
| Migration job | `alembic upgrade head` | `NOVAPRYX_MIGRATOR_PASSWORD` |
| API | Image default command | `NOVAPRYX_API_PASSWORD` and `NOVAPRYX_ORIGIN=https://<frontend-host>` |
| Worker | `celery -A novapryx.workflows.worker:celery_app worker --loglevel=INFO --concurrency=2` | `NOVAPRYX_API_PASSWORD` and `NOVAPRYX_BROKER` |
| Beat | `celery -A novapryx.workflows.worker:celery_app beat --loglevel=INFO --schedule=/tmp/novapryx-beat` | `NOVAPRYX_BROKER` |

Run the migration job successfully before starting the API and worker. Keep one Beat instance so a single scheduler queues workflow sweeps. Give the worker and Beat the same `rediss://` broker URL with `ssl_cert_reqs=required` in its query string. Configure the public API endpoint to terminate HTTPS and forward to container port `8000`. Set the API health probe to `GET /health/ready`. [Celery Redis TLS configuration](https://docs.celeryq.dev/en/stable/userguide/configuration.html#broker-use-ssl)

Use the exact browser origin in `NOVAPRYX_ORIGIN`, with HTTPS and no trailing slash. FastAPI's CORS and CSRF checks use this origin. Leave `NOVAPRYX_LOCAL_HTTP` unset. If authorized model calls are needed, share one stable `NOVAPRYX_CREDENTIAL_KEY` between the API and worker and configure the provider through the app. Leave cloud Ollama unset unless running a supported local endpoint inside the same host setup. Lead scoring uses its deterministic rules when model quotation is unavailable. `NOVAPRYX_DISABLE_DELIVERY=1` blocks Slack and SMTP for all workspaces. Before allowing delivery on a separate non-demo deployment, configure the intended workspace and controlled destinations.

### Compact hosted Ollama

To run model-assisted Support cases on Render, deploy `infra/ollama` as a separate Docker web service. Set its health check to `/health/ready`. The image installs `smollm2:135m-instruct-q4_0`. The relay accepts only this model for bounded chat and case classification and requires a bearer token for model requests.

Generate a random deployment token and set it as `NOVAPRYX_MODEL_TOKEN` on the model service. Set the same value as `NOVAPRYX_HOSTED_OLLAMA_TOKEN` on the NovaPryx API, along with its public HTTPS service origin in `NOVAPRYX_OLLAMA_ORIGIN`. Enable Ollama in the workspace's **Providers** settings. Free Render services share monthly instance hours and can sleep, so Support puts unavailable model requests in its review queue.

The hosted relay serves the compact model with a 32-token output limit. It supports model discovery, streamed chat, and structured support calls. Use **Providers → Test connection** to discover models, then run a short stream test. OpenAI is optional. Configure its key in the workspace after setting a stable server-side `NOVAPRYX_CREDENTIAL_KEY`. The stream can fall back before output begins, and each attempt records its own latency and available token usage.

The Render portfolio deployment deliberately disables external delivery. On an authorized delivery deployment, configure `NOVAPRYX_DELIVERY_WORKSPACE`, the Slack channel and token, and the SMTP sender and credentials. Both channels require approval by an eligible second person, current lead consent, and workspace authorization. Test with the isolated transport fixtures in `backend/tests/test_leads.py` and `test_smtp_transport.py`. Check **Workflows** for the reason a send was blocked. When provider acceptance is uncertain, use the recorded evidence to reconcile the outcome before attempting any resend.

## Deploy the frontend

Import the GitHub repository in Vercel. Set the root directory to `web`, framework to Next.js and Node.js version to 22. Enable Vercel system environment variables and set `NOVAPRYX_API_ORIGIN` to the hosted FastAPI HTTPS origin in the deployment environment. Next.js uses this value at build time for its same-origin `/api/v1/` rewrite. Redeploy after changing the API origin. Use the same frontend hostname the API is configured to accept. [Vercel project configuration](https://vercel.com/docs/project-configuration) · [Next.js rewrites](https://nextjs.org/docs/app/api-reference/config/next-config-js/rewrites)

## Verify a deployment

1. Check the API's `/health/live` and `/health/ready` endpoints. Check `/openapi.json` for the API schema.
2. Open an interactive shell in the API container and run `python -m novapryx.bootstrap --email you@example.org --workspace "Demo workspace" --seed-demo` with a fresh demo account. The command queues two synthetic leads and disables Slack and email delivery in the new workspace. Create a separate Manager through the Team screen.
3. Sign in through the frontend and confirm that requests reach the API. Open **Leads** and confirm that the worker scores the two synthetic leads. Approve the hot lead as the second user and check that the execution records the approval and blocks external delivery. Verify delivery separately with approved test destinations. For a fresh walkthrough, create a new demo workspace with a new disposable email.
4. Check rollout, migration, worker and Beat logs if the flow stalls. If the browser rejects an authenticated write, check the exact `NOVAPRYX_ORIGIN` value and that the frontend was built with the correct API origin.
5. Open `/demo` in a signed-out browser and change the scoring evidence. The sample leads and review walkthrough work without accounts, model calls or external delivery. This is a browser exercise. The authenticated workflow in step 3 checks persisted jobs and approvals.
