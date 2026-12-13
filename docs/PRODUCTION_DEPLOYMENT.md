# PulseRisk production deployment

This guide describes the container deployment in this repository. It does not create cloud infrastructure, TLS certificates, an identity provider, or provider credentials.

## Deployment topology

~~~mermaid
flowchart LR
    B[Browser] --> EDGE[External TLS + Authentication Proxy]
    EDGE --> WEB[React static app / Nginx]
    WEB -->|Static assets| B
    WEB -->|REST and SSE /api| API[FastAPI: one worker]
    API --> DB[(PostgreSQL)]
    MIG[Alembic migration job] --> DB
    API --> BINANCE[Binance market streams]
    API --> GROQ[Groq chat API]
    API --> OLLAMA[Ollama embeddings]
~~~

Only the frontend port is published. The API and PostgreSQL containers stay on a private Compose network. The published frontend port binds to loopback by default and should be reached through an external TLS and authentication proxy.

## Prerequisites

- Docker Engine with the Docker Compose plugin.
- A trusted upstream authentication proxy / identity provider.
- Your own Groq API key for LLM-backed features.
- A reachable Ollama endpoint with the configured embedding model.
- TLS and domain configuration at the upstream proxy.
- Secure off-host storage for database backups.

## Create secrets

~~~bash
cp .env.example .env
mkdir -p secrets
chmod 700 secrets
umask 077
openssl rand -hex 32 > secrets/postgres_admin_password.txt
openssl rand -hex 32 > secrets/postgres_password.txt
openssl rand -hex 32 > secrets/trusted_proxy_secret.txt
# Supply your own GROQ_API_KEY securely through your secrets manager.
# Do not commit the key or add it to a VITE_* variable.
printf '%s' "$GROQ_API_KEY" > secrets/groq_api_key.txt
chmod 444 secrets/*.txt
~~~

The Groq command requires your key to be supplied securely in the shell. The repository contains no credentials. Set the source file paths in .env if you use a different secret directory.

The secrets directory remains mode 0700 on the host. File-backed Compose secrets in standalone Docker Compose are read-only bind mounts; the files need read permission for the non-root API UID and PostgreSQL's postgres UID inside their respective containers. Keep the containing host directory private and do not make the secrets directory or files part of the repository.

The database bootstrap account (POSTGRES_ADMIN_USER) is used only by the
PostgreSQL container's first-start initialization and backup/restore commands.
The init script creates a separate POSTGRES_USER runtime/migration account,
sets it as owner of the public schema, and grants it schema-level privileges.
The API and Alembic migration job receive only this application account's
password file. Production uses a separate named volume from the local
development database; existing development data is not silently reused.

The trusted-proxy secret must also be configured in the upstream authentication proxy. That proxy must authenticate every request, remove caller-supplied X-PulseRisk-* headers, and inject its own X-PulseRisk-Proxy-Token, X-PulseRisk-User and X-PulseRisk-Role headers. Admin role is required for monitoring start/stop. Nginx forwards those headers; it does not authenticate users. Never expose the backend directly to untrusted clients or bypass the identity proxy.

## Configure environment

The Compose file uses .env for non-secret settings and host file paths. Secret values are mounted as Docker secrets and read by the backend from *_FILE variables.

| Variable | Purpose |
| --- | --- |
| POSTGRES_DB / POSTGRES_USER | Database name and least-privilege application role |
| POSTGRES_ADMIN_USER | PostgreSQL bootstrap / backup administrator |
| POSTGRES_ADMIN_PASSWORD_SOURCE_FILE | Host path to bootstrap administrator password |
| POSTGRES_PASSWORD_SOURCE_FILE | Host path to application-role password |
| GROQ_API_KEY_SOURCE_FILE | Host path to Groq key file |
| PULSERISK_TRUSTED_PROXY_SECRET_SOURCE_FILE | Host path to proxy shared-secret file |
| GROQ_MODEL | Groq model identifier |
| PULSERISK_OLLAMA_BASE_URL | Ollama URL reachable from API container |
| PULSERISK_EMBEDDING_MODEL | Installed Ollama embedding model |
| PULSERISK_HTTP_BIND / PULSERISK_HTTP_PORT | Private host bind and frontend port |
| PULSERISK_SENTRY_DSN | Optional backend-only Sentry error reporting DSN |
| PULSERISK_CORS_ORIGINS | Explicit browser origins for cross-origin deployments |

Secret source file paths in the example are relative to the deployment Compose file. Keep the default same-origin frontend/API topology; CORS is empty / deny-by-default in that arrangement. Never set wildcard CORS for credentialed requests.

For externally managed PostgreSQL, provision the application role and schema grants separately and adapt the Compose database/migration dependency to that managed service. Configure POSTGRES_SSL_MODE=verify-full and POSTGRES_SSL_CA_FILE in the API and migration containers. The bundled Compose network uses POSTGRES_SSL_MODE=disable only for its private Docker bridge.

## Build and start

Run from the repository root:

~~~bash
docker compose --env-file .env -f deployment/docker-compose.prod.yml config
docker compose --env-file .env -f deployment/docker-compose.prod.yml up -d --build
~~~

Compose waits for PostgreSQL health, runs the one-off Alembic migration job, then starts FastAPI and the frontend. Review the migration job:

~~~bash
docker compose --env-file .env -f deployment/docker-compose.prod.yml logs migrate
docker compose --env-file .env -f deployment/docker-compose.prod.yml ps
~~~

The API intentionally runs one Uvicorn worker. Assistant conversation locks and rate limiting are process-local; do not increase workers or replicas until these controls are replaced with shared/distributed implementations.

The Ollama endpoint must be reachable from the API container. Docker Desktop normally resolves host.docker.internal; on Linux, verify that route or set PULSERISK_OLLAMA_BASE_URL to a reachable endpoint. Install the selected embedding model on that server before using RAG.

## Smoke checks and monitoring

~~~bash
curl -fsS http://127.0.0.1:8080/nginx-health
curl -fsS http://127.0.0.1:8080/api/health/live
curl -fsS http://127.0.0.1:8080/api/health/ready
docker compose --env-file .env -f deployment/docker-compose.prod.yml logs --tail=200 api
docker compose --env-file .env -f deployment/docker-compose.prod.yml logs --tail=200 frontend
~~~

Liveness confirms the API process is responding. Readiness performs a PostgreSQL query and returns 503 if the database is unavailable. /api/system/status reports monitoring and individual worker states and requires trusted-proxy identity in production. Monitoring remains manually controlled; an authorized admin must start it after deployment. JSON request logs are emitted to stdout and omit query strings, cookies, authorization headers, bodies and credentials. For centralized exception reporting, supply PULSERISK_SENTRY_DSN through the API service environment. The optional Sentry integration disables default PII collection and is not required for startup or CI; leave it unset when no error-reporting account is configured.

The frontend calls same-origin /api URLs by default; Nginx proxies them to FastAPI. For an intentional cross-origin deployment, build with VITE_API_BASE_URL and add the exact browser origin to PULSERISK_CORS_ORIGINS. VITE_* values are public build-time configuration, not secrets.

## Migrations

Before every release:
1. Create a PostgreSQL backup and verify the dump file is non-empty.
2. Review Alembic revision diffs and release notes.
3. Deploy the migration job and inspect its logs.
4. Verify readiness and authenticated application routes.
5. Keep the previous image available until smoke checks finish.

Compose runs python -m alembic upgrade head before API start. To run it manually:

~~~bash
docker compose --env-file .env -f deployment/docker-compose.prod.yml run --rm migrate
~~~

For local development, start the root PostgreSQL service with docker compose up -d db, then run python -m alembic upgrade head.

## Backup and recovery

Create a custom-format logical backup:

~~~bash
./scripts/backup_postgres.sh
~~~

Backups are written under backups/ with restrictive local permissions. Copy them to encrypted off-host storage and define retention. This repository does not configure a remote backup destination or automated schedule.

Restore is destructive and requires explicit confirmation:

~~~bash
CONFIRM_RESTORE=YES ./scripts/restore_postgres.sh backups/pulserisk-postgres-YYYYMMDDTHHMMSSZ.dump
~~~

The dump preserves object ownership. Restore with the bootstrap administrator so objects retain the application role as owner; the production initialization script must have created that role before the restore. Restore during a maintenance window. Verify the target database, inspect restore output, then run Alembic validation and application smoke tests. Schedule restore drills; an untested backup is not a verified recovery plan.

## Security boundaries and remaining operational work

- Production startup fails closed unless trusted-proxy mode and a secret are configured. The upstream proxy must strip and re-inject identity headers.
- The API port is not host-published; PostgreSQL is not host-published.
- CORS is deny-by-default for cross-origin browser traffic.
- The current rate limiter is in-memory and single-process; it is not a distributed quota system.
- Groq, PostgreSQL and proxy secrets are loaded from mounted files, not the frontend bundle.
- The initial deployment uses one API worker due to process-local locks.
- TLS, identity-provider configuration, secret rotation, firewall policy, off-host backup retention and restore drills are operator responsibilities.
- No live deployment, cloud credentials, TLS endpoint, provider credentials or backup restore environment were available during repository changes.

This deployment configuration is a production-oriented baseline, not proof of production readiness. Require environment-specific security review, integration/load tests and successful deployment and restore drills before claiming production readiness.
