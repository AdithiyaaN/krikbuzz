# Krikbuzz Live

Krikbuzz Live is a real-time cricket match centre with a live ball feed, scorecards, predictions, leaderboard, fan chat, AI commentary, and Ask the Match.

- **Live frontend:** [krikbuzz-live on Vercel](https://krikbuzz-live-r4vnpmv4r-adithiyaans-projects.vercel.app/)
- **Backend API:** [Krikbuzz Live on Railway](https://chic-art-production-bfc3eebc.up.railway.app/)
- **Source:** [AdithiyaaN/krikbuzz on GitHub](https://github.com/AdithiyaaN/krikbuzz)

The demo match is driven by a persistent simulator. The application does not currently ingest a real cricket data feed.

## Features and status

| Feature | Implementation status |
|---|---|
| JWT signup, login, logout, fan/admin authorization | Implemented |
| Persisted cricket deliveries, scorecard and replay | Implemented |
| WebSocket ball feed with ticket authentication and replay cursors | Implemented |
| Single-controller demo simulator with persisted state | Implemented |
| Prediction markets, settlement and leaderboard | Implemented |
| Persisted fan chat, moderation and rate limits | Implemented |
| AI commentary worker with durable jobs and deterministic fallback | Implemented; provider status depends on backend configuration |
| Ask the Match grounded in persisted match facts | Implemented locally with an independent Groq-capable provider setting; production verification is listed in the AI usage log below |
| External live cricket data feed | Not implemented; demo data is simulator-generated |

## Technology and architecture

- **Frontend:** React 19, TypeScript, Vite 8, Tailwind CSS
- **Backend:** Python 3.11+, FastAPI, Pydantic Settings, SQLAlchemy 2, Alembic
- **Database:** PostgreSQL is the source of truth for users, matches, deliveries, predictions, chat and AI work
- **Realtime:** Native WebSockets, PostgreSQL `LISTEN/NOTIFY`, and REST replay from persisted sequence cursors
- **Background processes:** Independent match simulator and commentary worker services
- **Hosting:** Vercel frontend and Railway API, simulator, commentary worker, and PostgreSQL

The backend is a modular monolith split into API, cricket engine, persistence and service modules. The simulator and commentary worker run as separate supervised processes. Ask the Match uses the same provider-neutral OpenAI-compatible adapter as other text tasks but has dedicated `ASK_AI_*` configuration, so enabling it does not change commentary or chat moderation.

See [ARCHITECTURE.md](ARCHITECTURE.md) for the component and data flow details.

## Local setup

### Requirements

- Node.js 20 or later and npm
- Python 3.11 or later
- PostgreSQL 14 or later

### Backend

```sh
cd backend
python3.11 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e '.[dev]'
cp .env.example .env
```

Edit `backend/.env` and set `DATABASE_URL`, a private `JWT_SECRET_KEY`, and `ADMIN_EMAIL`. Use a local PostgreSQL database for development. Then:

```sh
alembic upgrade head
python -m app.simulator init-demo
```

Run these commands from the `backend/` directory, each in its own terminal:

```sh
uvicorn app.main:app --host 0.0.0.0 --port 8000
python -m app.simulator run
python -m app.commentary_worker
```

The admin bootstrap command can promote the account matching `ADMIN_EMAIL` after it has registered:

```sh
python -m app.cli bootstrap-admin
```

### Frontend

From the repository root:

```sh
npm ci
cp .env.example .env.local
npm run dev
```

The Vite development server uses port 3000. By default, `/api` and `/ws` are proxied to `http://127.0.0.1:8000`.

## Environment variables

Use the tracked templates as a reference. Never commit `.env` files, provider keys, database credentials, or JWT secrets.

- Frontend: root [`/.env.example`](.env.example), copied to `.env.local` locally.
- Backend: [`backend/.env.example`](backend/.env.example) for development and [`backend/.env.production.example`](backend/.env.production.example) for production.

| Variable | Used by | Purpose |
|---|---|---|
| `VITE_API_BASE_URL` | Frontend build | API prefix or origin; normally `/api` behind a same-origin proxy |
| `VITE_API_PROXY_TARGET` | Vite development server only | Local backend target for `/api` and `/ws` |
| `DATABASE_URL` | Backend services | PostgreSQL URL; in Railway use the private PostgreSQL reference |
| `JWT_SECRET_KEY` | Backend API | Private signing key; never expose to the browser |
| `APP_ENV`, `ADMIN_EMAIL`, `ALLOWED_ORIGINS` | Backend API | Runtime mode, administrator bootstrap target, and explicit browser origin allowlist |
| `AI_PROVIDER`, `AI_MODEL`, `AI_BASE_URL`, `AI_API_KEY`, `AI_REQUEST_TIMEOUT_SECONDS` | Commentary worker and shared AI service | Commentary provider configuration; `none` selects deterministic commentary |
| `ASK_AI_PROVIDER`, `ASK_AI_MODEL`, `ASK_AI_BASE_URL`, `ASK_AI_API_KEY`, `ASK_AI_REQUEST_TIMEOUT_SECONDS` | Backend API only | Independent Ask the Match provider; Groq uses `openai_compatible`, `openai/gpt-oss-20b`, and `https://api.groq.com/openai/v1` |
| `MODERATION_PROVIDER`, `MODERATION_MODEL`, `MODERATION_BASE_URL`, `MODERATION_API_KEY`, `MODERATION_TIMEOUT_SECONDS` | Backend API only | Independent chat moderation configuration; `none` uses deterministic checks without an LLM |

Provider keys belong in the backend host's secret store. Do not create `VITE_*` provider key variables. `ASK_AI_API_KEY` is supplied to Railway as a secret and must not be printed in logs or committed.

## Deployment

### Railway backend

Deploy the backend directory as the root for each backend service. Configure separate, persistent services:

| Service | Startup command |
|---|---|
| API | `uvicorn app.main:app --host 0.0.0.0 --port $PORT --workers 2` |
| Simulator | `python -m app.simulator run` |
| Commentary worker | `python -m app.commentary_worker` |

Use Railway's PostgreSQL private URL reference for `DATABASE_URL`. Set backend secrets and `ALLOWED_ORIGINS` in the appropriate services. Run migrations as a controlled release step; do not run database reset commands against a populated deployment. Initialize the stable `demo` match only when it does not already exist. The simulator's PostgreSQL advisory lock prevents multiple active controllers.

For Ask the Match with Groq, set these variables on the **API service only**:

```text
ASK_AI_PROVIDER=openai_compatible
ASK_AI_MODEL=openai/gpt-oss-20b
ASK_AI_BASE_URL=https://api.groq.com/openai/v1
ASK_AI_REQUEST_TIMEOUT_SECONDS=12
ASK_AI_API_KEY=<set the Groq secret directly in Railway>
```

Do not place the key in Vercel. Leave `AI_*` and `MODERATION_*` unchanged when configuring only Ask the Match.

### Vercel frontend

Connect the repository to Vercel and build from the repository root using the existing npm build script. Set `VITE_API_BASE_URL` at build time to `/api` when a same-origin proxy is configured, or to the public Railway API origin for direct cross-origin API calls. The Railway API must allow the exact Vercel origin in `ALLOWED_ORIGINS`; do not use a wildcard. WebSocket traffic needs an HTTPS-to-WSS upgrade path to `/ws`, and the API must accept the frontend origin and WebSocket ticket subprotocols.

See [backend/DEPLOYMENT.md](backend/DEPLOYMENT.md) for operational details, health probes, proxy requirements and recovery guidance.

## API and WebSocket contracts

HTTP API routes use the `/api` prefix. Match IDs in public routes are match slugs, including the stable demo slug `demo`.

| Method and path | Description |
|---|---|
| `GET /api/health` | Liveness response `{"status":"ok"}` |
| `GET /api/health/ready` | Database readiness |
| `POST /api/auth/signup` | `{email,password,name}`; returns `{token,user}` |
| `POST /api/auth/login` | `{email,password}`; returns bearer token and user |
| `POST /api/auth/logout` | Revoke current access token |
| `POST /api/auth/ws-ticket` | Authenticated, short-lived single-use WebSocket ticket |
| `GET /api/matches` | Match list and current score summaries |
| `GET /api/matches/:id` | Match and scorecard detail |
| `GET /api/matches/:id/balls?since=<seq>` | Persisted ball replay in ascending match sequence order |
| `POST /api/matches/:id/predictions` | Authenticated prediction submission; see API schema for market fields |
| `GET /api/matches/:id/leaderboard` | Match prediction leaderboard |
| `GET /api/matches/:id/chat?since=<seq>` | Independently sequenced chat replay |
| `POST /api/matches/:id/chat` | Authenticated chat submission, moderation and rate limiting |
| `POST /api/matches/:id/ask` | Authenticated Ask the Match request `{question}` |
| `GET /api/matches/:id/commentary?since=<seq>` | Persisted commentary replay |
| `POST /api/matches/:id/simulate` | Admin-only request to start the demo simulator |

Signup returns the required `{token,user}` shape. Login also returns `access_token` and `token_type` compatibility fields. Protected routes use `Authorization: Bearer <token>`; user roles are assigned and checked by the backend.

WebSocket connection contract:

```text
/ws?matchId=<id>&since=<seq>
```

Obtain a ticket from `POST /api/auth/ws-ticket`, then connect using subprotocols `krikbuzz-live-v1` and `krikbuzz-ticket.<ticket>`. The service also accepts independent `sinceChatSeq` and `sinceCommentarySeq` cursors. Events include `ball` (monotonically increasing `seq` per match), `chat.message`, `ai.commentary`, and `heartbeat`. REST replay is authoritative and each event stream has its own cursor.

## AI usage and verification log

| Capability | Provider configuration | Actual verification status |
|---|---|---|
| Ask the Match | Dedicated `ASK_AI_*` settings; Groq OpenAI-compatible API and model `openai/gpt-oss-20b` when enabled. Reads persisted match facts, rejects unsupported numeric claims, and returns a deterministic response when unavailable. | Production variables and API deployment are in place. A public grounded request returned HTTP 200 with persisted match facts, but the Groq provider returned HTTP 403 and the API used its deterministic fallback. **Real Groq generation is not verified or currently working**; replace/authorize the Railway `ASK_AI_API_KEY`, then retest until the response reports `openai_compatible` and `openai/gpt-oss-20b`. |
| AI commentary | Separate `AI_*` settings and durable commentary worker. With `AI_PROVIDER=none`, the worker persists deterministic commentary; with `openai_compatible`, it can call the configured text provider. | Implementation is covered by local backend tests. Production provider configuration and a real provider request are **not asserted here**. |
| Chat moderation | Separate `MODERATION_*` settings. With `MODERATION_PROVIDER=none`, deterministic moderation checks run; `openai_compatible` enables the configured AI moderator. | Implementation and moderation behavior are covered by local tests. Production provider configuration and a real moderation-provider request are **not asserted here**. |

No provider API key or test-user credential is included in this repository.

## Tests and validation

The previous local full backend run recorded **151 passed and 21 skipped**. Those results cover local automated tests; the skipped PostgreSQL integration tests require a separately configured `KRIKBUZZ_TEST_POSTGRES_URL` and do not establish production database verification.

The frontend scripts are:

```sh
npm run lint   # ESLint and TypeScript type check
npm run build  # Vite production build
```

For backend tests, from `backend/` with the development environment activated:

```sh
pytest -q
```

## Known limitations

- Demo cricket events are generated by the simulator; there is no external cricket data provider.
- AI answer quality depends on provider availability and the facts retrieved from the database. The deterministic fallback is not an LLM response.
- Real Groq production behavior must be verified after the API service has the dedicated Ask Match settings and a valid Railway secret.
- PostgreSQL integration tests need an isolated test database. A local SQLite test run does not verify production PostgreSQL behavior.
- WebSocket delivery and replay require the API and proxy to support persistent WebSocket connections and upgrade headers.
