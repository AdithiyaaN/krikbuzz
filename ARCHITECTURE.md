# Krikbuzz Live — Architecture

## System Diagram

```mermaid
graph TB
    Browser["Browser\n(React 19 / TypeScript)"]

    subgraph Vercel ["Vercel (Static CDN)"]
        FE["React/Vite Build\ndist/index.html"]
    end

    subgraph Railway ["Railway"]
        API["FastAPI API\nuvicorn (2 workers)"]
        SIM["Demo Simulator\npython -m app.simulator run"]
        COM["Commentary Worker\npython -m app.commentary_worker"]
        PG[("PostgreSQL\nManaged")]
    end

    Browser -- "HTTPS /api/*" --> API
    Browser -- "WSS /ws" --> API
    Browser -- "HTML/JS/CSS" --> FE

    API -- "SQLAlchemy pool\n+ LISTEN/NOTIFY" --> PG
    SIM -- "Advisory lock\n+ INSERT balls/notifications" --> PG
    COM -- "Row-locked job queue\n+ INSERT commentary" --> PG

    API -- "NOTIFY → WebSocket push" --> Browser
```

---

## Frontend

**Entry:** `src/main.tsx` → `src/App.tsx`

Key components:

| File | Purpose |
|---|---|
| `src/App.tsx` | Route/view orchestration, auth state |
| `src/auth/AuthContext.tsx` | JWT storage, login/logout, token expiry event |
| `src/live/LiveFeedContext.tsx` | WebSocket lifecycle, replay, event dispatch |
| `src/api/client.ts` | Typed HTTP client, `VITE_API_BASE_URL` resolution |
| `src/api/contracts.ts` | TypeScript API types |
| `src/components/MatchCentre.tsx` | Live scorecard, ball feed |
| `src/components/PredictionsView.tsx` | Prediction markets UI |
| `src/components/LeaderboardView.tsx` | Leaderboard |
| `src/components/ChatView.tsx` | Fan chat |
| `src/components/AiAnalystView.tsx` | Ask the Match |

The API base URL is resolved from `import.meta.env.VITE_API_BASE_URL` at build time (defaults to `/api`). The Vite dev server proxies `/api` and `/ws` to `VITE_API_PROXY_TARGET`.

---

## Backend

**Entry:** `backend/app/main.py` → `create_app()` → `app`

```
backend/
  app/
    main.py              # FastAPI app factory, WebSocket handler, lifespan
    api/
      router.py          # Assembles all sub-routers under /api
      routes/
        health.py        # GET /api/health, /ready, /background, /pool
        auth.py          # signup, login, register, ws-ticket, logout
        matches.py       # GET /matches, /matches/:id, /matches/:id/balls
        predictions.py   # POST /matches/:id/predictions, GET leaderboard
        chat.py          # POST /matches/:id/chat
        ai.py            # POST /matches/:id/ask
        admin.py         # POST simulate, admin/simulator/start
    core/
      config.py          # Pydantic Settings, production validation
      database.py        # Engine factory, session factory, pool diagnostics
      execution.py       # DatabaseExecution semaphore, DatabaseBusy
      logging.py         # Structured JSON logging
    models/              # SQLAlchemy ORM models
    schemas/             # Pydantic request/response schemas
    services/
      auth.py            # JWT creation, password hashing
      websocket.py       # ConnectionManager, NotificationListener, replay
      simulator.py       # Ball simulation logic
      commentary.py      # Durable AI commentary worker
      ai.py              # Shared OpenAI-compatible text adapter and separate provider factories
      moderation.py      # Chat moderation adapter
      ask_match.py       # Ask the Match grounding
      matches.py         # Match state restoration
      predictions.py     # Market creation, bucket scoring, settlement
      chat.py            # Chat persistence, rate limiting, notifications
      users.py           # User bootstrap
      process_status.py  # Heartbeat tracking for simulator/commentary
    cricket/
      engine.py          # Ball outcome engine (runs, wickets, extras)
      statistics.py      # Batting/bowling averages, run rate, overs format
      types.py           # Domain enums and types
    simulator.py         # CLI + advisory-lock controller
    commentary_worker.py # CLI entry point for commentary worker
    cli.py               # Admin CLI (bootstrap-admin)
```

### AI provider boundaries

Ask the Match uses `ASK_AI_PROVIDER`, `ASK_AI_MODEL`, `ASK_AI_BASE_URL`,
`ASK_AI_API_KEY`, and `ASK_AI_REQUEST_TIMEOUT_SECONDS`. Its provider instance
is initialized by the API and is independent from the commentary provider
(`AI_*`) and chat moderator (`MODERATION_*`). The initial Groq-compatible
configuration uses `openai_compatible` with `openai/gpt-oss-20b` and
`https://api.groq.com/openai/v1`. Credentials remain server-side. Ask Match
retrieves persisted match facts before generation and retains deterministic
fallback behavior when no provider is configured or a request fails.

---

## Data Model

```mermaid
erDiagram
    User {
        UUID id PK
        string username UK
        string email UK
        string hashed_password
        string role
        bool is_active
        int token_version
    }
    WebSocketTicket {
        UUID id PK
        UUID user_id FK
        datetime expires_at
        bool used
    }
    Team {
        UUID id PK
        string name
        string short_name UK
    }
    Match {
        UUID id PK
        string slug UK
        UUID home_team_id FK
        UUID away_team_id FK
        string status
        UUID current_innings_id FK
    }
    MatchCycle {
        UUID id PK
        UUID match_id FK
        int cycle_number
        string status
        string result
    }
    Innings {
        UUID id PK
        UUID match_id FK
        UUID cycle_id FK
        int innings_number
        UUID batting_team_id FK
        int runs
        int wickets
        int legal_balls
    }
    Ball {
        UUID id PK
        UUID innings_id FK
        UUID match_id FK
        bigint seq
        int over_number
        int ball_number
        JSON payload
    }
    PredictionMarket {
        UUID id PK
        UUID match_id FK
        UUID innings_id FK
        int over_number
        string status
        int opening_total_runs
        int actual_runs
    }
    Prediction {
        UUID id PK
        UUID user_id FK
        UUID market_id FK
        string bucket
        bool correct
    }
    ChatMessage {
        UUID id PK
        UUID match_id FK
        UUID user_id FK
        bigint chat_seq
        string text
    }
    AICommentaryJob {
        UUID id PK
        UUID ball_id FK
        UUID match_id FK
        bigint commentary_seq
        string status
        string text
    }
    ProcessHeartbeat {
        UUID id PK
        string process_type
        datetime last_seen_at
    }

    User ||--o{ WebSocketTicket : issues
    User ||--o{ Prediction : places
    User ||--o{ ChatMessage : sends
    Match ||--o{ MatchCycle : has
    Match ||--o{ Innings : has
    Match ||--o{ Ball : contains
    Match ||--o{ PredictionMarket : has
    Match ||--o{ ChatMessage : receives
    Match ||--o{ AICommentaryJob : generates
    Innings ||--o{ Ball : records
    PredictionMarket ||--o{ Prediction : receives
    Ball ||--o| AICommentaryJob : triggers
```

---

## Simulator Lifecycle

1. `python -m app.simulator run` starts and immediately tries `pg_try_advisory_lock` on `krikbuzz:simulator:demo`.
2. If the lock is held by another process, this instance exits cleanly. Only one simulator controls `demo` at a time.
3. The locked controller calls `prepare_demo_state()` once — idempotent, creates teams/match/innings if absent.
4. Each tick (default 2–4 seconds): `step_simulator()` generates a ball outcome, writes a `Ball` row with an incrementing `seq` (from a PostgreSQL sequence), then issues `pg_notify('match:<match_id>', '<seq>')`.
5. At the end of an over: creates a `PredictionMarket` for the next over if one doesn't exist. At over 20: settles the last market, marks the innings complete, waits, then starts the next innings/cycle.
6. The process heartbeats into `process_heartbeats` every 10 seconds for `GET /api/health/background` monitoring.
7. On SIGTERM/SIGINT: releases the advisory lock and exits cleanly.

---

## Ball Persistence and Sequence Numbering

- Each ball has a `seq` value from a per-match PostgreSQL sequence (`nextval`).
- Sequences are strictly increasing and never reused, even across innings or simulator restarts.
- `GET /api/matches/:id/balls?since=<seq>` returns all balls after `seq` ordered by `seq`.
- WebSocket clients send `?since=<seq>` to replay from their last-known sequence.

---

## WebSocket Replay and Live Handoff

```
Client                        API Server
  |                               |
  |-- POST /api/auth/ws-ticket -->|
  |<-- {ticket} ----------------- |
  |                               |
  |-- WS /ws?matchId=X&since=N -->|  (subprotocols: krikbuzz-live-v1, krikbuzz-ticket.<t>)
  |                               |-- validate ticket (single-use, DB delete)
  |                               |-- acquire dispatch_lock
  |                               |-- register subscription in ConnectionManager
  |                               |-- query Ball rows WHERE seq > N   ← replay snapshot
  |                               |-- release dispatch_lock
  |                               |   (notifications buffered during snapshot)
  |<-- replay events (seq > N) ---|
  |<-- live events (via NOTIFY) --|
  |<-- heartbeat every 20s -------|
  |                               |
  |-- (disconnect) ------------->|
  |                               |-- unregister subscription
```

If the client reconnects, it passes its last received `seq` to resume without gaps. The `dispatch_lock` prevents a race between replay and in-flight notifications.

---

## Predictions and Settlement

1. The simulator calls `prepare_over_market()` before each over — creates a `PredictionMarket` row in `open` status with the current innings total as the opening baseline.
2. Users call `POST /api/matches/:id/predictions` with `{innings, over, bucket}`. Buckets: `0-4`, `5-9`, `10-14`, `15-19`, `20+`.
3. At over completion, the simulator calls `settle_market()`: computes `actual_runs = end_total - opening_total`, determines the correct bucket, and marks each `Prediction.correct` accordingly.
4. `GET /api/matches/:id/leaderboard` aggregates correct predictions per user, ordered by score.

---

## Chat Moderation

1. Client sends `POST /api/matches/:id/chat` with `{text}`.
2. Rate limit: 5 messages per 10 seconds per user (checked before moderation).
3. Deterministic checks (always active): length limit, profanity word list.
4. If `MODERATION_PROVIDER=openai_compatible`: sends text to the configured model; a structured response determines `allow`/`reject`.
5. Provider timeout or error returns HTTP 503 (retryable). A deterministic or AI block returns HTTP 422.
6. Accepted messages are persisted with a PostgreSQL sequence value (`chat_seq`) and broadcast via `pg_notify`.

---

## AI Commentary and Fallback

1. The commentary worker polls the `ai_commentary_jobs` table for jobs in `pending` status.
2. Each ball created by the simulator inserts a `pending` job row.
3. The worker claims a job with `SELECT … FOR UPDATE SKIP LOCKED` and calls `AI_PROVIDER` to generate a commentary line grounded in the ball payload.
4. If the provider call fails or times out, the worker retries up to `AI_COMMENTARY_MAX_ATTEMPTS` times. After max attempts, it writes a deterministic fallback commentary string.
5. Completed jobs have status `done` and a `commentary_seq`. The API broadcasts them via NOTIFY.
6. Multiple commentary workers can run safely (row-level locking prevents duplicate processing).

---

## Ask the Match

1. Client sends `POST /api/matches/:id/ask` with `{question}`.
2. The handler in `app/services/ask_match.py` assembles a prompt grounded in the current match state (score, innings, recent balls, teams).
3. The grounded prompt is sent to `AI_PROVIDER`.
4. If `AI_PROVIDER=none` or the provider is unavailable, a deterministic answer based on current state is returned.
5. Per-user rate limit: `AI_ASK_RATE_LIMIT` requests per `AI_ASK_RATE_WINDOW_SECONDS`.

---

## Authentication and Authorization

- Registration: argon2 password hash stored; username uniqueness enforced.
- Login: returns a short-lived JWT (default 15 minutes, HS256) in `token`/`access_token`.
- WebSocket: single-use ticket (UUID, 60-second TTL) obtained from `POST /api/auth/ws-ticket`; passed as a WebSocket subprotocol rather than a URL parameter.
- Token version: `User.token_version` increments on logout/revocation; active WebSocket connections check this every 20 seconds and close with code 4401 if revoked.
- Admin role: set via `python -m app.cli bootstrap-admin`; required for simulator start and `GET /api/health/background`.
- CORS: `ALLOWED_ORIGINS` must be an explicit JSON array; wildcards are rejected in production.

---

## Scaling Strategy and Trade-offs

| Concern | Current approach | Trade-off |
|---|---|---|
| WebSocket fan-out | PostgreSQL LISTEN/NOTIFY per API process | No Redis required; each API process reconnects on notification drop |
| Simulator exclusivity | PostgreSQL advisory lock | Only one `demo` simulator at a time; horizontally scaling simulators requires separate match slugs |
| Commentary jobs | Row-level locking (`SKIP LOCKED`) | Multiple workers safe; job recovery on worker crash via lease expiry |
| Auth state | `token_version` in DB | Re-checks DB every 20s per connection; cheap point-read |
| Prediction settlement | Synchronous in simulator tick | No separate job queue needed; settlement is atomic with over completion |
| Database pool | Per-process `DATABASE_POOL_SIZE` + overflow | Multiple API workers multiply pool connections; size accordingly |
| Chat rate limiting | In-process counter + DB atomic check | Multi-process deployments rely on DB-side check for correctness |

---

## Known Bottlenecks

- PostgreSQL LISTEN/NOTIFY is a single-channel broadcast. Under very high fan-out (thousands of concurrent WebSocket connections), consider a dedicated pub/sub layer.
- Each API process holds its own LISTEN connection. Two workers means two LISTEN connections but correct fan-out to their respective subscribers.
- The demo simulator is single-threaded and sequential. It is not designed for high-frequency ticks.
- `Ask the Match` and AI commentary share the same `AI_PROVIDER` rate limits. Under heavy concurrent use, provider rate limits will surface as 503 errors.
