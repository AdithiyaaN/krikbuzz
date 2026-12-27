# Phase 14 load and reliability benchmark

`phase14_load.py` runs the real FastAPI app, demo simulator and commentary worker against a dedicated local PostgreSQL database. It exercises 1, 10, 25 and 50 viewers, periodic WebSocket reconnects and an API restart, safe concurrent chat, live commentary, a sustained run, and an optional PostgreSQL restart. The script refuses a non-local database or a database name that does not contain `loadtest` or `phase14`, and it refuses databases with existing match, user, ball, chat or prediction rows.

The harness needs the backend virtualenv, PostgreSQL, `httpx` and `websockets` (already installed by this backend environment). It does not add dependencies. The harness explicitly sets the commentary provider to `none` to measure infrastructure with asynchronous deterministic commentary. No external provider request is made.

## Run

Create a fresh local test database, for example `krikbuzz_phase14_loadtest`, and start the isolated PostgreSQL server. From the repository root:

```sh
export DATABASE_URL='postgresql+psycopg://YOUR_LOCAL_USER@127.0.0.1:55432/krikbuzz_phase14_loadtest'
backend/.venv/bin/python backend/loadtest/phase14_load.py \
  --clients 50 \
  --duration-seconds 45 \
  --sustained-seconds 180 \
  --api-workers 1 \
  --pgdata /path/to/isolated/postgres/data \
  --pg-ctl /opt/homebrew/bin/pg_ctl \
  --interrupt-postgres
```

`--interrupt-postgres` stops the isolated cluster for five seconds and restarts it. Omit that option to leave PostgreSQL uninterrupted. Do not point this harness at a development or production database. The database must be empty; use a newly created dedicated database for each complete run.

The harness applies Alembic migrations and initializes the demo match. It creates one fan account per viewer plus a rate-limit test account, verifies concurrent predictions while the first market is open, then starts the real simulator and commentary worker. It stops the processes it starts when the run ends. The API restart and commentary-worker restart tests are included by default.

The JSON report defaults to `backend/loadtest/results/phase14_latest.json`; process logs go to a run-specific `logs/` subdirectory. The report includes environment details, scenario durations, p50/p95/p99 delivery latency, connection and replay counts, REST latency/statuses, process CPU/RSS samples, PostgreSQL activity/settings, commentary delay/retry/fallback counts, correctness audits and target results. Provider latency is explicitly marked unavailable when no external provider is configured.

The defaults take about eight minutes, excluding setup and recovery waits. Both duration options and client count can be changed. At least 50 clients are required so the mandatory concurrency scenarios still run.

## Phase 14.2 acceptance runs

Use one fresh local database per run. Run the following command three times with different database names and output files. A full sequence takes about 17 minutes. It runs the 1, 10 and 25 viewer stages for 45 seconds, four 50 viewer stages for 60 seconds each, then the 50 viewer sustained stage for 600 seconds. The API restarts during the reconnect stage and the commentary worker restarts after the sustained stage.

```sh
cd backend
DATABASE_URL="$DEDICATED_LOADTEST_URL" .venv/bin/python loadtest/phase14_load.py \
  --clients 50 --duration-seconds 45 --sustained-seconds 600 \
  --api-workers 1 --output loadtest/results/phase142_1.json
```

Use `--from-50` with a fourth empty database for an independent control. Its JSON includes only the regular 50 viewer scenario, so its full-suite pass flag is false. Both modes use deterministic commentary. The test process sets a JWT lifetime long enough for the run.

The live deadline check compares client receive time with the persisted delivery timestamp. Each stage checks persisted deliveries against each viewer's connection windows before REST gap repair. A delivery with a full second of continuous connectivity counts as late if its WebSocket arrival is missing or exceeds one second. The latency distribution also includes live samples at the session boundaries. Client and server must share a clock for this measurement. Each stage polls for zero checked-out connections, subscriptions, database operations and notification tasks after disconnect.

### Controlled scheduling reproduction

With the virtualenv active in `backend`, set `KRIKBUZZ_TEST_POSTGRES_URL` to a **migrated local Phase 14 database with the demo match**. Run `.venv/bin/python -m loadtest.pool_reproduction`. This creates a disposable fan and ticket and fills a test application pool with 15 read transactions. An event-loop timer releases them after 250 ms while an actual WebSocket handshake attempts checkout. The JSON includes backend PIDs, probe ID, thread count, observed hold time, timer lag and handshake result. The shorter two-second checkout timeout applies only to this probe.
