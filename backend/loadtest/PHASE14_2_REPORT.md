# Phase 14.2 database execution and capacity

## Reproduced failure

The WebSocket handler ran synchronous ticket consumption and match lookup on the asyncio event loop. A pool checkout there could block the same loop that needed to advance finished HTTP requests into FastAPI's dependency cleanup. A controlled test filled the original 5 + 10 pool with real PostgreSQL read transactions, scheduled cleanup on the loop after 250 ms, and attempted a real single-use ticket handshake. The test used a two-second pool timeout to bound the reproduction.

| Controlled probe | Distinct PostgreSQL backends | Threads at start | Actual hold | Release timer lag | Handshake |
| --- | ---: | ---: | ---: | ---: | --- |
| Before | 15 | 4 | 2,018.32 ms | 1,768.31 ms | Rejected |
| After | 15 | 4 | 251.41 ms | 1.40 ms | Accepted |

This establishes a resource starvation mechanism and explains how the API could lose responsiveness while PostgreSQL reported idle transactions. The probe deliberately schedules dependency cleanup. It cannot retrospectively identify the owners of every checkout during the earlier 25-viewer incident. Exhaustion of all AnyIO worker threads was not required to reproduce the stall. The earlier listener fix and auth read commit left this synchronous handshake path in place.

## Ownership and recovery

| Before | After |
| --- | --- |
| FastAPI yielded a synchronous session across dependency resolution, route execution and response cleanup. | A worker creates the session, runs one operation, materializes a response and closes the session before returning. Remaining read or failed transactions roll back on close. |
| Async chat, Ask Match, logout and handshake handlers could call SQLAlchemy directly on the event loop. | Only the database portions run in workers. Provider waits, message sends, and socket reads run outside those sessions. Auth returns a validated user profile. |
| Replay and token checks used an independent thread scheduling path. | Ticket issuance, consumption, replay, notification reads, revocation checks and REST operations share a per-process admission limit. |
| A disconnected caller could stop awaiting a worker that still owned a connection. | Worker completion owns the permit. Cancellation waits for that worker's cleanup, and application shutdown drains admitted work. |

The initial limit is **10 operations per API worker**, with a **4-second** admission deadline. Admission is capped at pool capacity minus one (minimum one slot). The API still has pool size 5 and overflow 10. The reserve accommodates existing chat sequence allocation. Backpressure produces HTTP 503 with Retry-After, or a retryable close on accepted sockets. A pre-accept close is a handshake rejection. One API, one simulator and one commentary process have a 46-connection upper bound, including the API's dedicated LISTEN connection. The benchmark PostgreSQL limit was 100.

Single-use ticket updates, prediction settlement, chat insertion and delivery persistence keep their service-owned transaction boundaries. The event loop fans out detached payloads through the existing bounded queues and independent cursors. The operation limiter uses the loop's shared executor.

## Acceptance measurements

One local Uvicorn worker on macOS arm64, 10 logical CPUs, 16 GiB RAM, PostgreSQL 16.16, Python 3.11.18. Each run uses a new database, actual demo simulator and commentary worker. External AI latency is excluded. Tests use a longer benchmark-only JWT lifetime to cover the sustained stage.

Each latency is measured from the delivery's stored occurrence timestamp to receipt on the local client. This includes persistence and broadcast scheduling. The harness checks deliveries against individual connection windows before REST repairs so replay cannot hide a missed live deadline. It also checks for zero active checkouts, admitted database operations, notification tasks and subscriptions at stage teardown.

| Run | Stage | Seconds | Distinct viewers | Measured arrivals | Median ms | p95 ms | p99 ms | Max ms | Late or missing live | Missing after replay | Duplicate / out of order |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| 1 | baseline_1_viewer | 45 | 1 | 18 | 9.728 | 22.406 | 22.406 | 22.406 | 0 | 0 | 0 / 0 |
| 1 | 10_viewers | 45 | 10 | 180 | 10.242 | 44.22 | 44.534 | 44.548 | 0 | 0 | 0 / 0 |
| 1 | 25_viewers | 45 | 25 | 450 | 10.734 | 13.731 | 18.3 | 19.496 | 0 | 0 | 0 / 0 |
| 1 | 50_viewers | 60 | 50 | 1200 | 11.056 | 19.354 | 57.217 | 57.514 | 0 | 0 | 0 / 0 |
| 1 | 50_periodic_reconnects_api_restart | 60 | 50 | 1171 | 10.004 | 17.033 | 50.634 | 50.869 | 0 | 0 | 0 / 0 |
| 1 | 50_concurrent_chat | 60 | 50 | 1200 | 10.156 | 18.733 | 20.584 | 20.951 | 0 | 0 | 0 / 0 |
| 1 | 50_commentary_active | 60 | 50 | 1200 | 12.059 | 15.737 | 21.825 | 23.901 | 0 | 0 | 0 / 0 |
| 1 | 50_sustained | 600 | 50 | 12000 | 11.599 | 18.09 | 24.527 | 57.21 | 0 | 0 | 0 / 0 |
| 2 | baseline_1_viewer | 45 | 1 | 18 | 10.075 | 23.028 | 23.028 | 23.028 | 0 | 0 | 0 / 0 |
| 2 | 10_viewers | 45 | 10 | 180 | 9.899 | 50.149 | 50.419 | 50.432 | 0 | 0 | 0 / 0 |
| 2 | 25_viewers | 45 | 25 | 475 | 10.56 | 14.937 | 17.858 | 18.388 | 0 | 0 | 0 / 0 |
| 2 | 50_viewers | 60 | 50 | 1200 | 10.806 | 17.484 | 20.733 | 21.384 | 0 | 0 | 0 / 0 |
| 2 | 50_periodic_reconnects_api_restart | 60 | 50 | 1187 | 9.744 | 15.236 | 20.241 | 21.337 | 0 | 0 | 0 / 0 |
| 2 | 50_concurrent_chat | 60 | 50 | 1200 | 10.625 | 18.526 | 19.9 | 20.269 | 0 | 0 | 0 / 0 |
| 2 | 50_commentary_active | 60 | 50 | 1200 | 12.409 | 24.403 | 185.871 | 194.94 | 0 | 0 | 0 / 0 |
| 2 | 50_sustained | 600 | 50 | 12000 | 12.349 | 18.602 | 24.862 | 57.883 | 0 | 0 | 0 / 0 |

## Run audits

| Run | Full suite | Pool peak / timeouts | Max checkout wait / hold, ms | HTTP 5xx | Completed commentary / balls | Missing / duplicate commentary | Worker recovered |
| --- | --- | --- | --- | ---: | --- | --- | --- |
| [1](results/phase142_1.json) | Pass | 10 / 0 | 31.828 / 292.739 | 0 | 397 / 397 | 0 / 0 | True |
| [2](results/phase142_2.json) | Pass | 10 / 0 | 22.38 / 280.232 | 0 | 397 / 397 | 0 / 0 | True |

## Regression evidence

167 passed, including 21 isolated PostgreSQL tests. The HTTP overload regression verifies 503, Retry-After and successful service once slots return. One existing Starlette TestClient deprecation warning. New PostgreSQL tests exercise three waves of 24 issued and consumed tickets, single use, pool recovery, cancellation during an uncommitted write, admission timeout and rollback. Existing tests cover auth and roles, replay ordering, moderation and AI waits, and prediction concurrency. ESLint, TypeScript and Vite build passed.

## Changed files

- Database scheduling and configuration in `app/core/execution.py`, `database.py`, `config.py`, `app/main.py`, `app/services/websocket.py`, and both backend environment examples.
- HTTP boundaries in `app/api/dependencies.py` and the admin, AI, auth, chat, health, matches and predictions routes.
- Regression tests in `tests/test_postgres_sequences.py` and `tests/test_auth.py`.
- Benchmark, controlled reproduction, instructions and measurements in `loadtest/`. Connection budgeting in `DEPLOYMENT.md`.

## Interpretation

This validates the measured local single-worker deployment with deterministic commentary. Remote networks, external AI requests and multi-worker production capacity require separate measurements. Earlier failure reports remain under `results/phase14_pool_*.json`. The first sequence used a shared HTTP client across stages and received the cancellation change at its planned API restart. Later sequences use stage-scoped HTTP clients and start with the final disconnect handling.
