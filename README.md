# Krikbuzz Live

Krikbuzz Live is an AI-powered cricket match centre with live ball-by-ball scores, predictions, leaderboards, fan chat, and an Ask the Match Q&A feature.

**Frontend:** React 19, TypeScript, Vite 8, Tailwind CSS  
**Backend:** FastAPI, SQLAlchemy 2, PostgreSQL, Alembic, native WebSockets  
**Workers:** Match simulator (advisory-locked), AI commentary worker (durable queue)

---

## Features

| Feature | Status |
|---|---|
| Live ball-by-ball score feed via WebSocket | ✅ Implemented |
| Ball history replay on (re)connect | ✅ Implemented |
| Predictions (over-bucket markets, settlement, leaderboard) | ✅ Implemented |
| Fan chat with deterministic moderation | ✅ Implemented |
| AI commentary worker (pluggable provider, deterministic fallback) | ✅ Implemented |
| Ask the Match (grounded Q&A against live match state) | ✅ Implemented |
| Demo match simulator (advisory-locked, single controller) | ✅ Implemented |
| JWT authentication (signup, login, token refresh) | ✅ Implemented |
| Admin role bootstrap | ✅ Implemented |
| AI chat moderation (openai_compatible adapter) | ✅ Implemented (disabled when `MODERATION_PROVIDER=none`) |
| Multi-innings match cycles | ✅ Implemented |
| PostgreSQL LISTEN/NOTIFY push | ✅ Implemented |
| AI commentary (pluggable, openai_compatible adapter) | ✅ Implemented (disabled when `AI_PROVIDER=none`) |
| Real cricket data feed integration | ❌ Not implemented (simulator only) |

---

## Technology Stack

- **React 19** — UI framework
- **TypeScript** — type-safe frontend
- **Vite 8** — build tool and dev server
- **Tailwind CSS v4** — utility CSS
- **FastAPI** — async Python web framework
- **SQLAlchemy 2** — ORM with async-friendly connection pool
- **Alembic** — database migrations
- **PostgreSQL** — single source of truth (LISTEN/NOTIFY, advisory locks, sequences)
- **psycopg v3** — async PostgreSQL driver
- **argon2-cffi** — password hashing
- **PyJWT** — JWT signing (HS256)
- **uvicorn** — ASGI server

---

## Local Development

### Prerequisites

- Node.js 20+
- Python 3.11+
- PostgreSQL 14+

### Frontend

```sh
npm install
cp .env.example .env.local
# Edit .env.local if your backend runs somewhere other than localhost:8000
npm run dev
# Vite dev server: http://localhost:3000
# /api and /ws are proxied to VITE_API_PROXY_TARGET (default http://127.0.0.1:8000)
```

### Backend

```sh
cd backend
python3.11 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -e '.[dev]'
cp .env.example .env
# Edit .env: set DATABASE_URL, JWT_SECRET_KEY, ADMIN_EMAIL
```

Apply migrations and initialize the demo match:

```sh
alembic upgrade head
python -m app.simulator init-demo
python -m app.cli bootstrap-admin
```

Run the three processes (each in its own terminal):

```sh
uvicorn app.main:app --host 0.0.0.0 --port 8000
python -m app.simulator run
python -m app.commentary_worker
```

---

## Environment Variables

### Frontend (`.env.local` or build env)

| Variable | Purpose | Default |
|---|---|---|
| `VITE_API_BASE_URL` | API prefix or origin | `/api` |
| `VITE_API_PROXY_TARGET` | Dev proxy target (dev only) | `http://127.0.0.1:8000` |

### Backend (`backend/.env`)

See [`backend/.env.example`](backend/.env.example) for the full list. Key variables:

| Variable | Purpose |
|---|---|
| `DATABASE_URL` | PostgreSQL connection string |
| `JWT_SECRET_KEY` | HS256 signing secret (≥32 chars) |
| `APP_ENV` | `development` or `production` |
| `ADMIN_EMAIL` | Account to promote as admin |
| `ALLOWED_ORIGINS` | JSON array of allowed browser origins |
| `AI_PROVIDER` | `none` or `openai_compatible` |
| `AI_API_KEY` / `AI_MODEL` / `AI_BASE_URL` | AI provider config (backend only) |
| `MODERATION_PROVIDER` | `none` or `openai_compatible` |

Production secrets reference: [`backend/.env.production.example`](backend/.env.production.example)

---

## Database Setup

```sh
# Create database (adjust credentials as needed)
createdb krikbuzz_live
psql krikbuzz_live -c "CREATE USER krikbuzz WITH PASSWORD 'your-password';"
psql krikbuzz_live -c "GRANT ALL ON DATABASE krikbuzz_live TO krikbuzz;"

# Run migrations
cd backend
alembic upgrade head

# Initialize demo match (idempotent)
python -m app.simulator init-demo
```

Migration versions (in order):

1. `20261224_0001` — users, WebSocket tickets
2. `20261224_0002` — match persistence (teams, matches, innings, balls)
3. `20261224_0003` — WebSocket ticket table
4. `20261224_0004` — predictions and markets
5. `20261224_0005` — market opening totals
6. `20261224_0006` — match chat
7. `20261224_0007` — AI capabilities (commentary queue)
8. `20261224_0008` — process heartbeats
9. `20261224_0009` — one commentary per ball constraint

---

## Test Login Instructions

After running `python -m app.cli bootstrap-admin`, the account configured in `ADMIN_EMAIL` gains admin privileges.

For a test user:

1. Open the app at `http://localhost:3000`
2. Click **Sign Up**, enter any email/username/password
3. Log in with the same credentials
4. Admin actions require the bootstrapped admin account

---

## API Contract

All routes are prefixed with `/api`.

### Health

| Method | Path | Description |
|---|---|---|
| GET | `/api/health` | Liveness — always `{"status":"ok"}` |
| GET | `/api/health/ready` | PostgreSQL readiness |
| GET | `/api/health/background` | Simulator + commentary worker + notification listener status |

### Authentication

| Method | Path | Body | Response |
|---|---|---|---|
| POST | `/api/auth/signup` | `{email, password, name}` | `{token, user}` |
| POST | `/api/auth/login` | `{email, password}` | `{token, access_token, user}` |
| POST | `/api/auth/register` | `{username, email, password}` | `{access_token, user}` |
| POST | `/api/auth/ws-ticket` | Bearer token required | `{ticket}` |
| POST | `/api/auth/logout` | Bearer token | 204 |

### Matches

| Method | Path | Auth | Description |
|---|---|---|---|
| GET | `/api/matches` | No | List all matches with current score |
| GET | `/api/matches/:id` | No | Full match detail |
| GET | `/api/matches/:id/balls?since=<seq>` | No | Ball history from sequence number |

### WebSocket

```
WS /ws?matchId=<id>&since=<seq>&sinceChatSeq=<n>&sinceCommentarySeq=<n>
Subprotocols: krikbuzz-live-v1, krikbuzz-ticket.<ticket>
```

Before connecting:
1. `POST /api/auth/ws-ticket` → obtain a single-use ticket
2. Connect with both subprotocols

Events received: `ball`, `chat.message`, `ai.commentary`, `heartbeat`

Reconnect from last known `seq`/`sinceChatSeq`/`sinceCommentarySeq` for seamless replay.

### Predictions

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/api/matches/:id/predictions` | Bearer | Place prediction `{innings, over, bucket}` |
| GET | `/api/matches/:id/leaderboard` | Bearer | Match leaderboard |

### Chat

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/api/matches/:id/chat` | Bearer | Send chat `{text}` or `{content}` |

### AI / Ask the Match

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/api/matches/:id/ask` | Bearer | Ask a question about the live match `{question}` |

### Admin / Simulator

| Method | Path | Auth | Description |
|---|---|---|---|
| POST | `/api/matches/:id/simulate` | Admin | Start simulator for `demo` match |
| POST | `/api/admin/simulator/start` | Admin | Start simulator |

---

## AI Usage Log

| Feature | Provider | Status |
|---|---|---|
| AI commentary | `AI_PROVIDER` env var, `openai_compatible` adapter | Enabled when configured; deterministic fallback when `AI_PROVIDER=none` |
| Chat moderation | `MODERATION_PROVIDER` env var, `openai_compatible` adapter | Enabled when configured; deterministic checks when `none` |
| Ask the Match | Same `AI_PROVIDER` adapter, grounded against live match state | Falls back to deterministic response when provider is unavailable |

No AI provider was live-tested in the default demo configuration (`AI_PROVIDER=none`). The `openai_compatible` adapter accepts any provider endpoint that speaks the OpenAI chat completion API (OpenAI, Gemini via compatibility endpoint, local models, etc.). Set `AI_PROVIDER=openai_compatible`, `AI_MODEL`, `AI_BASE_URL`, and `AI_API_KEY` to enable it.

---

## Deployment

See [`backend/DEPLOYMENT.md`](backend/DEPLOYMENT.md) for the full production guide.

**Short version:**

1. Railway: deploy three services — API, simulator, commentary worker — plus managed PostgreSQL.
2. Vercel: deploy the frontend with `VITE_API_BASE_URL` pointing at the Railway API.
3. Set `ALLOWED_ORIGINS` on the backend to include the Vercel domain.
4. Run `alembic upgrade head` as the Railway API's start command prefix (once).
5. Run `python -m app.simulator init-demo` once after migrations.

Railway configuration files: [`railway.toml`](railway.toml) (API), [`railway-simulator.toml`](backend/railway-simulator.toml), [`railway-commentary.toml`](backend/railway-commentary.toml)

Vercel configuration: [`vercel.json`](vercel.json)

---

## Validation Results

```
Backend tests: 146 passed, 21 skipped (PostgreSQL-specific, require KRIKBUZZ_TEST_POSTGRES_URL)
Frontend lint: 0 errors
Frontend build: success (dist/assets/index-*.js ~284 kB, gzip ~84 kB)
```

---

## Known Limitations

- WebSocket connections require a valid JWT ticket. Anonymous viewing is not supported.
- The match simulator only operates on the `demo` slug. It uses a PostgreSQL advisory lock to prevent duplicate controllers.
- AI commentary and Ask the Match fall back to deterministic responses when `AI_PROVIDER=none` (the default).
- No real cricket data source is integrated; all match data comes from the internal simulator.
- The PostgreSQL-specific tests (migration and sequence tests) require a separate test database.
- Multiple API workers each maintain their own WebSocket manager and notification listener. Event fan-out uses PostgreSQL LISTEN/NOTIFY; a brief notification miss recovers via replay on the next client reconnect.
