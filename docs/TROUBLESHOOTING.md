# NovaPryx Troubleshooting Guide

## 1. 403 Request verification failed on login or writes

- **Cause:** `NOVAPRYX_ORIGIN` on the FastAPI backend does not match the exact browser origin (`https://novapryx.vercel.app` in production or `http://localhost:3000` locally, with no trailing slash).
- **Fix:** Set `NOVAPRYX_ORIGIN` to the exact origin and ensure `NOVAPRYX_LOCAL_HTTP` is unset in HTTPS production so `__Host-novapryx_session` and `__Host-novapryx_login` cookies carry `Secure` and `HttpOnly`.

## 2. Frontend cannot reach backend on Vercel

- **Cause:** `NOVAPRYX_API_ORIGIN` was missing or changed without redeploying Vercel. Next.js bakes `/api/v1/:path*` rewrites at build time (`web/next.config.ts`).
- **Fix:** Set `NOVAPRYX_API_ORIGIN=https://<your-render-api>.onrender.com` in Vercel environment variables and trigger a redeploy.

## 3. Slow initial request on Render free tier

- **Cause:** Render free web services spin down after inactivity. The first request to `/api/v1/auth/csrf` or `/health/ready` wakes the container (typically 15–45 seconds).
- **Fix:** Wait for the initial wakeup or upgrade to an always-on instance for uninterrupted Celery Beat schedules.

## 4. Database connection or migration errors

- **Cause:** Using a pooled hostname instead of the direct PostgreSQL hostname, missing TLS settings, or running the API with `novapryx_migrator` instead of `novapryx_api`.
- **Fix:**
  1. Run `infra/postgres/roles.sql` as the database owner to create `novapryx_migrator` and `novapryx_api`.
  2. Run `alembic upgrade head` with `NOVAPRYX_MIGRATOR_PASSWORD`.
  3. Run the API and worker with `NOVAPRYX_API_PASSWORD` (which cannot bypass PostgreSQL Row-Level Security).
  4. Set `NOVAPRYX_DB_SSLMODE=verify-full` and `NOVAPRYX_DB_SSLROOTCERT=/etc/ssl/certs/ca-certificates.crt` on cloud deployments.

## 5. Ollama unreachable from Docker or cloud

- **Local Docker Desktop:** Set `NOVAPRYX_OLLAMA_ORIGIN=http://host.docker.internal:11434` in `.env` and ensure Ollama is listening on the host.
- **Cloud / Render:** A cloud backend cannot reach `127.0.0.1:11434` on your laptop. Deploy `infra/ollama` as a separate authenticated Render service and set `NOVAPRYX_OLLAMA_ORIGIN` + `NOVAPRYX_HOSTED_OLLAMA_TOKEN` on the API service.

## 6. External Slack or Email delivery shows "Blocked"

- **Cause:** Delivery is intentionally safeguarded unless `NOVAPRYX_DISABLE_DELIVERY` is unset/not `"1"`, `NOVAPRYX_DELIVERY_WORKSPACE` matches the workspace UUID, the lead has `consent=True`, a second person approved the exact draft digest, and valid `NOVAPRYX_SLACK_*` or `NOVAPRYX_SMTP_*` credentials are configured.
