# Production deployment and operations

This guide describes the current implementation. It does not deploy resources or provision credentials.

## Architecture

Use a static frontend host and a long-running backend host, with managed PostgreSQL as the source of truth:

```text
Browser --HTTPS--> Static React/Vite app
   |                 same-origin /api and /ws
   +-------------> HTTPS reverse proxy / ingress
                          |
                 FastAPI API service (one or more workers)
                    |             |
                    |             +-- PostgreSQL LISTEN/NOTIFY per API worker
                    +-- PostgreSQL
                    |       |-- persisted match, chat, prediction and AI state
                    |       |-- simulator advisory lock and sequence values
                    |       +-- durable commentary queue and process heartbeats
                    |
            simulator service (one controller for `demo`)
            commentary worker service (one or more workers)
```

Keep the API, simulator and commentary worker as three independently supervised, long-running services. PostgreSQL stores all authoritative delivery and job state. `LISTEN/NOTIFY` is a wake-up mechanism; replay queries recover committed rows if a notification is missed. No Redis, broker, container platform or serverless function is required.

### Hosting choice

For a first deployment, use a managed PostgreSQL service and a PaaS that supports static assets, always-on web services, background workers and WebSocket upgrades. Render is a straightforward single-provider option for static frontend hosting, API, simulator and commentary worker services; use its managed PostgreSQL and place the API behind its TLS ingress. Railway is a similar alternative. Fly.io is an option when the team is comfortable operating app machines and Postgres compatibility; it typically involves more explicit infrastructure operations. These are product-fit comparisons, not a live availability or feature guarantee.

Illustrative small-production monthly budget (USD, before tax, bandwidth overages and AI usage): static frontend **$0–$20**, API service **$7–$30**, simulator **$7–$30**, commentary worker **$7–$30**, managed PostgreSQL **$15–$60**; estimated combined range **$36–$170/month**. These are rough planning estimates, not current vendor quotes. Provider tiers, region, backups, minimum always-on instances and egress change the total. Verify current pricing before choosing a provider. AI provider cost is separate and usage-dependent.

Avoid a serverless-only backend: long-lived WebSockets, the match simulator and the durable commentary worker require persistent processes. A static frontend can still be hosted on a static/CDN product.

## Environment variables

Use [`backend/.env.production.example`](.env.production.example) as the complete list. Set backend values in the backend host's secret/configuration store and `VITE_API_BASE_URL` in the frontend build environment. Never commit actual `.env` files.

| Variable | Purpose | Production guidance |
| --- | --- | --- |
| `APP_ENV` | Runtime environment | Must be `production`; enables production validation |
| `DATABASE_URL` | PostgreSQL connection string | Use managed PostgreSQL, TLS (`sslmode=require` or provider guidance), URL-encode reserved password characters |
| `JWT_SECRET_KEY` | HS256 JWT signing key | Generate at least 64 random characters; no example/development values |
| `JWT_ALGORITHM` | JWT algorithm | Keep `HS256`; only supported HMAC variants are accepted |
| `ACCESS_TOKEN_EXPIRE_MINUTES` | Access token lifetime | Default 15 minutes |
| `ADMIN_EMAIL` | Existing account to promote with bootstrap command | Protect the mailbox and restrict command access |
| `ALLOWED_ORIGINS` | Browser frontend origins | JSON array of HTTPS origins; no wildcard |
| `AI_PROVIDER` | AI adapter selection | `none` uses deterministic answers/commentary; enable provider only when configured |
| `AI_MODEL`, `AI_BASE_URL`, `AI_API_KEY` | Provider model, endpoint and credential | Backend process only; never set these as `VITE_*` variables |
| `AI_REQUEST_TIMEOUT_SECONDS` | AI call timeout | Default 8; provider timeout falls back/retries without blocking ball delivery |
| `MODERATION_PROVIDER` | Chat moderation adapter | `none` leaves deterministic checks enabled and AI moderation disabled; `openai_compatible` enables contextual moderation |
| `MODERATION_MODEL`, `MODERATION_BASE_URL`, `MODERATION_API_KEY` | Moderation model, endpoint and credential | Backend secrets only; provider failures reject uncertain chat with retryable HTTP 503 |
| `MODERATION_TIMEOUT_SECONDS` | Moderation request timeout | Default 2 seconds; bounded and independent of persistence/broadcast |
| `VITE_API_BASE_URL` | Frontend API prefix or origin | Prefer `/api` behind same-origin proxy; public build-time configuration only |

The settings validator rejects a production SQLite URL, missing origins, non-HTTPS origins, known placeholder JWT keys, and incomplete `openai_compatible` settings. Defaults in `.env.example` are for local development only. Keep `VITE_API_PROXY_TARGET` out of production; it configures the Vite development proxy only.

Generate a JWT secret with a secure random generator, for example:

```sh
python -c 'import secrets; print(secrets.token_urlsafe(64))'
```

## First deployment and migrations

1. Provision PostgreSQL and create a restricted application role/database. Keep a separate migration role if the host supports it.
2. Set backend secrets and `ALLOWED_ORIGINS` before starting the application. Set `APP_ENV=production` and confirm readiness rejects bad settings.
3. Build the frontend with `VITE_API_BASE_URL=/api` (or the public API origin if cross-origin is intentionally used).
4. Take a pre-migration backup for an existing database.
5. Run `alembic upgrade head` once as a release/pre-deploy command. Multiple concurrent API instances must not each run migrations at startup.
6. Bootstrap the configured administrator account after that account is registered:

   ```sh
   cd backend
   python -m app.cli bootstrap-admin
   ```

7. Initialize the demo match once if it does not already exist: `python -m app.simulator init-demo`. It is idempotent and does not delete history.
8. Start the API, simulator and commentary worker using the commands below. Check all three health endpoints before opening traffic.

### Process commands and health checks

Run all commands from `backend/` with the production environment injected by the host:

```sh
# API web service; set the platform-provided port. Use a modest worker count first.
uvicorn app.main:app --host 0.0.0.0 --port "$PORT" --workers 2

# Dedicated long-running process; PostgreSQL advisory lock allows one controller.
python -m app.simulator run

# Dedicated durable commentary processor; more than one is safe.
python -m app.commentary_worker
```

The `--workers 2` example means two independent API processes. Each runs its own WebSocket manager and a dedicated PostgreSQL notification connection. Pool settings apply per process: `DATABASE_POOL_SIZE` (default 5) plus `DATABASE_MAX_OVERFLOW` (default 10), with a 30-second default checkout timeout. Set these values consistently in the API, simulator and commentary worker environments.

Each API process admits up to `DATABASE_EXECUTION_LIMIT` synchronous database operations (default 10). Admission waits up to `DATABASE_EXECUTION_WAIT_SECONDS` (default 4). HTTP overload returns 503 with `Retry-After`. An accepted WebSocket can close with 1013 and recover through a fresh ticket and replay. A pre-accept rejection uses the ASGI handshake rejection behavior of the server. Admission is capped below pool capacity to leave room for chat sequence creation, which may briefly use another connection. Keep at least two database connections available to the API when serving chat. Idle viewers use no request-pool slots.

Use this upper-bound connection budget before changing worker or pool counts:

```text
API workers * (pool_size + max_overflow + 1 listener connection)
+ simulator processes * (pool_size + max_overflow)
+ commentary worker processes * (pool_size + max_overflow)
+ migrations, admin tools and reserved PostgreSQL headroom
<= PostgreSQL max_connections
```

The simulator's advisory-lock connection is already inside its SQLAlchemy pool limit. With defaults, one API worker, one simulator and one commentary worker can open at most 46 application connections (16 + 15 + 15), before migration/admin headroom. Three API workers with one simulator and one commentary worker can open at most 78. Keep a separate reserve for PostgreSQL administration and maintenance; do not scale API workers without recalculating this budget.

Configure the platform to restart an unexpectedly exited process. Send `SIGTERM`, allow a short grace period, then `SIGKILL` only if it does not exit. API shutdown closes its local sockets, stops its notification thread and disposes the engine. Simulator shutdown stops its loop and releases the PostgreSQL advisory lock. Worker shutdown stops polling and removes its heartbeat; in-flight jobs recover after the configured lease (`AI_COMMENTARY_LEASE_SECONDS`, default 60 seconds).

Probe these endpoints:

| Endpoint | Meaning |
| --- | --- |
| `GET /api/health` | API process liveness only |
| `GET /api/health/ready` | `SELECT 1` database readiness |
| `GET /api/health/background` | Requires active demo simulator lock, at least one recent commentary worker heartbeat, and a connected API notification listener |

The background endpoint returns `503` when any required process is absent. It checks the actual simulator advisory lock and recent worker heartbeats rather than inferring worker state from API health. Heartbeat freshness is 35 seconds; a service that is starting or restarting will report degraded until its first heartbeat.

Admin-only `POST /api/admin/simulator/start` remains available for development or platforms that allow child-process creation. In production, prefer a separately supervised simulator service. The endpoint's child is not a substitute for a service-level restart policy.

## Reverse proxy and frontend

Prefer serving frontend and API from the same public origin. The proxy must preserve `/api` paths and forward `/ws` as a WebSocket upgrade. Example Nginx locations (replace upstream names):

```nginx
location /api/ {
    proxy_pass http://krikbuzz_api;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
}

# Declare in the Nginx `http` block:
# limit_req_zone $binary_remote_addr zone=auth_api:10m rate=10r/m;
location ~ ^/api/auth/(login|register)$ {
    limit_req zone=auth_api burst=5 nodelay;
    limit_req_status 429;
    proxy_pass http://krikbuzz_api;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
}

location = /ws {
    proxy_pass http://krikbuzz_api/ws;
    proxy_http_version 1.1;
    proxy_set_header Upgrade $http_upgrade;
    proxy_set_header Connection "upgrade";
    proxy_set_header Host $host;
    proxy_read_timeout 3600s;
}

location / {
    try_files $uri $uri/ /index.html;
}
```

The API's `ALLOWED_ORIGINS` must exactly include the frontend's HTTPS origin. CORS is configured for bearer `Authorization` headers and does not enable cookies. WebSocket tickets are short-lived, single-use, and carried in a WebSocket subprotocol, never in the URL; redact `Sec-WebSocket-Protocol` from proxy/header logs. Use TLS for browser/API and PostgreSQL connections. The frontend derives `wss:` from an HTTPS API URL and persists only its access token in local storage; there are no frontend provider secrets.

All three Python processes write one JSON object per log line to stdout. Records contain timestamp, severity, logger and message, plus a small allowlist of operational IDs/counters. Exception messages are omitted to avoid leaking connection strings or user input; the log retains the exception type. Configure the host to capture stdout, retain logs for the incident window and restrict log access.

If serving frontend and backend on separate origins, set `VITE_API_BASE_URL` to the HTTPS API origin and put that exact frontend origin in `ALLOWED_ORIGINS`. CORS protects HTTP browser calls; the WebSocket handler independently verifies `Origin`.

## Authentication and security operations

- Passwords use Argon2. Public registration always assigns `user`; clients cannot choose roles. Promote the configured email with the backend CLI only.
- JWTs are HMAC signed and expire after 15 minutes by default. Authorization uses the bearer header; there is no cookie auth.
- Logout increments `token_version`, invalidates REST access immediately and removes unused WS tickets. A socket on the same API process is closed immediately. Sockets on another API worker recheck token version at 20-second heartbeat intervals and close within about 20 seconds. This bounded delay is accepted for initial multi-process deployment; immediate cluster-wide logout would require shared revocation fan-out (or another shared channel).
- Tickets are stored as SHA-256 hashes, expire after 30 seconds and are consumed atomically once. Connection cap is five per user per API process by default. Queue overflow closes the slow client with code 1013; reconnect and replay recover persisted events.
- Registration/login do not currently have a shared application-level attempt limiter. Apply ingress rate limiting to `/api/auth/login` and `/api/auth/register` before public traffic (the Nginx example above allows 10 requests per minute per IP with a burst of 5); tune this for legitimate shared networks and the audience. Until that ingress control is active, do not expose the API publicly. Chat and Ask Match already enforce database-coordinated per-user limits.
- Never log Authorization headers, JWTs, WebSocket ticket subprotocols, passwords, AI keys, chat bodies or Ask Match question text. Application logs use event categories and IDs only. Limit access to provider and platform logs.

## PostgreSQL migrations, backups and restore

The Alembic chain ends at `20261224_0009_one_commentary_per_ball`. It enforces one commentary record per delivery; it does not reset matches or sequences. Apply upgrades with:

```sh
cd backend
alembic current
alembic upgrade head
alembic current
```

Never use `alembic downgrade`, drop/recreate, `Base.metadata.drop_all`, or test fixtures against production. Use a pre-migration snapshot/backup and test the upgrade on a restored staging copy first. New migrations should be reviewed, additive where practical, and applied once by the release process.

### Logical backup

Use a dedicated least-privileged backup credential injected by the environment. The custom format includes schema, data and sequence state:

```sh
pg_dump --format=custom --no-owner --file="krikbuzz-$(date -u +%Y%m%dT%H%M%SZ).dump" "$BACKUP_DATABASE_URL"
```

Encrypt the file at rest, restrict access, copy it off the database host, and apply a retention policy. Prefer the managed provider's automated backups and point-in-time recovery as the primary protection. A manual dump is not a substitute for PITR on a production match service.

### Restore drill

Restore into a new empty database (not over the live database), then validate schema and representative match state:

```sh
createdb krikbuzz_restore_check
pg_restore --no-owner --dbname="$RESTORE_DATABASE_URL" krikbuzz-backup.dump
```

Point a staging API at the restored database, verify `alembic current`, `/api/health/ready`, match list, ball replay and prediction/chat history. For a real recovery, stop writes or put the service in maintenance mode, restore to a new database, validate, update the application `DATABASE_URL` secret, then restart all three processes. Preserve the original database until recovery is confirmed. Restore the dump's PostgreSQL major-version compatibility and extension requirements according to the provider.

Run and record a restore drill at least quarterly and before material schema changes. Define RPO/RTO with the product owner and select backup/PITR retention to meet them; the codebase does not set those business targets.

## Failure and recovery behavior

| Failure | Expected behavior and operator action |
| --- | --- |
| PostgreSQL unavailable at API startup | The API process can start, but `/api/health/ready` returns `503`; the listener reconnects and requests fail without a database. Keep the service out of traffic until readiness succeeds. |
| Database disconnect during API operation | SQLAlchemy `pool_pre_ping` replaces stale pooled connections on checkout. A failed request returns an error; retry safe reads/actions from the client. |
| API restart | Persisted matches, users, chat, predictions, jobs and sequence state remain in PostgreSQL. WebSockets reconnect and replay. |
| Simulator restart | Advisory lock releases with its database session. Startup rebuilds state from persisted balls and uses existing per-match sequence allocation; it does not reset history. A second controller cannot acquire the lock. |
| Simulator database connection loss | The process checks its lock session before a step and attempts to reacquire ownership before producing more deliveries. If another controller acquired the lock, it stops. |
| Commentary worker restart | Claimed jobs remain durable. A processing job becomes claimable after its lease expires; row locking prevents simultaneous claims. Retries are bounded by `AI_COMMENTARY_MAX_ATTEMPTS`. |
| PostgreSQL LISTEN disconnect | Listener logs recovery, reconnects with a bounded connection timeout and schedules database catch-up; REST/replay remains authoritative. |
| AI provider timeout/outage | Ball persistence and live score delivery are independent. Commentary retries then reaches its configured terminal status; Ask Match returns deterministic persisted facts. |
| Slow WebSocket or queue full | Bounded per-connection queue closes the client with 1013; its independent cursors let it replay missed persisted events on reconnect. |
| Prediction settlement failure | The simulator logs the settlement context and exits the step transaction; the supervisor restarts it. Settlement is idempotent and can be retried by the simulator. Inspect simulator logs and market state. |
| Chat rate-limit concurrency | PostgreSQL row locking serializes per-user windows across API processes; blocked sends return 429. Moderation-blocked messages return 422 and are not persisted/broadcast. |

Run the repository tests and operational checks after deploy. The tests cover PostgreSQL sequence allocation/rollback, simulator lock, concurrent ticket use, chat rate limits, commentary claim recovery, prediction settlement and listener replay recovery. They do not fully simulate infrastructure-level packet loss, provider account outages, a real browser's slow receive buffer, or platform process termination; run those as staging exercises before production traffic.

## Troubleshooting

- **`DATABASE_URL` validation fails:** set the same URL in all three backend service environments; production must use PostgreSQL and valid TLS settings. Do not copy a developer `.env` file.
- **Migration command cannot find settings:** run `alembic` from `backend/` or provide environment variables to the process. Alembic and FastAPI use the same validated Pydantic settings.
- **Health background returns 503:** check simulator service logs and advisory-lock owner; verify at least one commentary worker writes heartbeats and the API's PostgreSQL listener can reconnect. Check SQLAlchemy connection budget.
- **No live updates but REST works:** inspect WebSocket upgrade forwarding, HTTPS/WSS, `ALLOWED_ORIGINS`, ticket endpoint responses, and redacted proxy logs. Close stale browser connections and replay from the last cursor.
- **AI commentary is absent:** check the commentary worker heartbeat, pending job status and provider settings. The worker is required for every delivery; `AI_PROVIDER=none` uses deterministic commentary for all deliveries.
- **Simulator appears idle:** verify the admin start request/response or managed simulator service. If `demo` advisory lock is held, find the active controller before stopping processes. Do not reset its sequences.
- **Restore or migration failure:** stop release progression, retain the pre-change database, capture sanitized logs, and restore/upgrade a separate staging copy. Never improvise a destructive production schema repair.
