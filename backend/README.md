# Krikbuzz Live backend

The backend is a FastAPI modular monolith backed by PostgreSQL. It uses SQLAlchemy 2, Alembic, bearer JWT authentication and native WebSockets. The API server, demo match simulator and AI commentary worker are separate processes.

## Local setup

Prerequisites: Python 3.11+ and PostgreSQL.

```sh
cd backend
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e '.[dev]'
cp .env.example .env
```

Edit `.env` with a local PostgreSQL URL, a random JWT secret of at least 32 characters, and an email for the account to bootstrap as administrator. `.env` is ignored by Git. Do not use the example values in production.

## First start and processes

Apply migrations and prepare the stable demo match. Initialization is idempotent and does not erase deliveries or reset sequence numbers.

```sh
alembic upgrade head
python -m app.simulator init-demo
python -m app.cli bootstrap-admin
```

Run these as three separately supervised processes from `backend/`:

```sh
uvicorn app.main:app --host 0.0.0.0 --port 8000
python -m app.simulator run
python -m app.commentary_worker
```

Use a process manager or three platform services in production. The simulator uses a PostgreSQL advisory lock, so only one process controls match slug `demo`. Commentary jobs are durably stored, claimed with row locks and recovered after a lease expires. Each process exits cleanly on termination signals; the platform should restart a process that exits unexpectedly.

Health endpoints:

- `GET /api/health`: API liveness.
- `GET /api/health/ready`: PostgreSQL readiness.
- `GET /api/health/background`: simulator lock, commentary-worker heartbeat and API notification-listener status. Returns `503` when any required background process is absent or unhealthy.

## Hackathon API contract compatibility

The contract routes coexist with the original frontend routes and share their existing services:

| Contract | Compatibility behavior |
| --- | --- |
| `POST /api/auth/signup` with exactly `email`, `password`, `name` | `name` is normalized and stored in the existing unique `username` field. Response has `token` and a public user object containing `name`, `username`, `email`, `id`, and role/status timestamps. No password hash is returned. |
| `POST /api/auth/register` | Remains available for the existing frontend with `{username,email,password}` and `access_token`. |
| `POST /api/auth/login` | Accepts `{email,password}` and returns both `token` and `access_token`. |
| Public user role | Existing database value `user` is preserved; public responses expose it as `fan`. Admin authorization continues to check the persisted `admin` role. |
| `POST /api/matches/{id}/predictions` | Accepts `{innings,over,bucket}` and the existing `{innings_id,over_number,bucket}` shape. Both map into the same prediction service and uniqueness constraint. |
| `GET /api/matches/{id}/leaderboard` | Filters `Prediction.match_id` in the database before grouping, ordering and pagination. The global `/api/leaderboard` remains available. |
| `POST /api/matches/{id}/chat` | Accepts `text` and the existing `content` field; both use the same moderation, rate-limit, persistence and notification path. |
| `POST /api/matches/{id}/simulate` | Admin-only; accepts the `demo` slug or its UUID. Other valid matches return `409` because this simulator only operates on `demo`. `/api/admin/simulator/start` remains available. |

The WebSocket URL remains `/ws?matchId={id}&since={seq}`. Before connecting, send `POST /api/auth/ws-ticket` with the bearer token, then negotiate subprotocols `krikbuzz-live-v1` and `krikbuzz-ticket.<ticket>`. The short-lived ticket is single-use and does not replace or expose the access token in the URL. Ball events retain `type: "ball"` and their match-scoped increasing integer `seq`; chat and commentary cursors remain independent.

## Configuration and deployment

See [DEPLOYMENT.md](DEPLOYMENT.md) for the production environment reference, deployment topology, reverse proxy, migrations, backup/restore, process operations and troubleshooting. [`.env.production.example`](.env.production.example) lists every production variable with placeholders.

Chat moderation uses deterministic checks when `MODERATION_PROVIDER=none`; AI moderation is then disabled and is not reported as active. Set `MODERATION_PROVIDER=openai_compatible`, `MODERATION_MODEL`, `MODERATION_BASE_URL` and `MODERATION_API_KEY` to enable the provider-neutral moderation adapter over the configured Phase 8 text-generation transport. The API key is read only from the environment. `MODERATION_TIMEOUT_SECONDS` bounds each request. Provider timeouts, provider rate limits or outages, and invalid structured output return HTTP 503 with a retryable message; messages are not persisted or broadcast. Deterministic blocks and AI moderation rejections return HTTP 422. Chat's own five-per-ten-second rate limit remains HTTP 429 and is checked before an AI request, with a second atomic check during persistence.

## Tests

```sh
pytest -q
```

The default suite uses isolated SQLite. PostgreSQL migration and concurrency tests are opt-in and create temporary schemas on the explicitly named test database:

```sh
KRIKBUZZ_TEST_POSTGRES_URL='postgresql+psycopg://test_user@127.0.0.1:5432/krikbuzz_test' pytest -q
```

Do not point `KRIKBUZZ_TEST_POSTGRES_URL` at production or a database containing data that must be preserved.
