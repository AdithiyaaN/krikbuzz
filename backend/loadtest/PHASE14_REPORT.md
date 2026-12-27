# Phase 14.1 pool and realtime report

This report records the pre-correction failures. The subsequent execution changes and capacity measurements are in the [Phase 14.2 report](PHASE14_2_REPORT.md).

## Outcome

**The pool issue is reduced but not fully resolved. The 50-viewer requirement is not passed.** The idle PostgreSQL notification reconnect loop is fixed, connection/task cleanup is improved, and the 1/10/25 staged run and a focused 50-viewer run passed. A targeted auth change now ends the read transaction immediately after user validation. The final full staged run still reproduced SQLAlchemy pool exhaustion while entering 50 after a clean 1/10/25 sequence. Earlier staged runs also failed intermittently (one while entering 25). Do not treat the focused 50 pass as a stable capacity result; the remaining pool cause is not conclusively resolved.

## Environment

- macOS 26.6.2, Apple Silicon arm64, 10 logical CPUs, 16 GiB RAM.
- Python 3.11.18; one Uvicorn worker.
- PostgreSQL 16.16 in a dedicated local Phase 14 test cluster, `max_connections=100`, `shared_buffers=128MB`.
- API pool: size 5, overflow 10, 30-second checkout timeout. Dedicated simulator, commentary worker and LISTEN connections are outside the API pool.
- Benchmarks used the real simulator. `AI_PROVIDER=none`; deterministic commentary ran, with no external provider latency measured.

## Results

The latest clean 1/10/25 staged run used 45 seconds at each level:

| Viewers | Connections | Ball events | Median / p95 / p99 latency | Missing / duplicate / out of order | Pool timeouts |
| ---: | ---: | ---: | ---: | ---: | ---: |
| 1 | 1/1 | 18 | 9.1 / 26.8 / 26.8 ms | 0 / 0 / 0 | 0 |
| 10 | 10/10 | 180 | 10.7 / 52.1 / 52.5 ms | 0 / 0 / 0 | 0 |
| 25 | 25/25 | 450 | 10.7 / 18.8 / 24.7 ms | 0 / 0 / 0 | 0 |

A separate focused 50-viewer run lasted 45 seconds and passed the regular connection/replay checks: 50/50 connected, 900 events, no unexpected disconnects, no replay gaps, duplicates or reordering, p95 28.4 ms and p99 30.7 ms. That focused run omitted the preceding stages, chat scenario, API-restart scenario, sustained run and worker-restart scenario.

Three full staged attempts failed intermittently. Two completed 1/10/25 then exhausted the pool while entering 50; one exhausted during the 25 stage after 1/10. The failures showed 15 API connections `idle in transaction` for over a minute and repeated `QueuePool limit of size 5 overflow 10 reached` errors. API logs included REST read timeouts, ticket failures and transport errors. A later clean 1/10/25 run had no pool timeouts. The checkout sampler shows `get_current_user` and match lookup as active call sites in the failing window, but did not capture a request path at the point the pool saturated. Ending the authenticated user read transaction did not prevent the final staged failure. These results leave the exact session/transaction lifetime issue unresolved and prevent a stable-capacity pass.

The successful focused 50 run recorded pool peak 15, no pool timeouts, maximum checkout wait about 101 ms, maximum hold about 604 ms, and 12 total PostgreSQL connections observed against `max_connections=100`. Sampled process CPU sum peaked at 100.2% and aggregate RSS at about 1.04 GiB. These process samples are local-machine observations, not production sizing guarantees. The full staged run after the auth transaction change still failed at the transition to 50, with `ConnectError`; its pool sampler had no timeout count before the failing window, then PostgreSQL snapshots showed all 15 API connections idle in transaction.

In the focused run, all 19 persisted balls had one completed deterministic commentary result, with no missing or duplicate commentary; measured persistence delay median was 139 ms and p95 279 ms. Prediction concurrency checks passed (50 accepted and 50 duplicate submissions rejected). Chat activity and rate-limit behavior were not exercised in that focused run.

## Diagnosis and changes

- The notification listener previously treated its one-second idle notification timeout as a connection failure, reconnecting and scheduling unnecessary catch-up work. It now keeps the connection and LISTEN registration alive through idle timeouts, reconnects with bounded exponential backoff only after real failures, and schedules one coalesced catch-up per match.
- Match notification replay is coalesced across subscribers. Per-connection and worker background tasks are tracked, cancelled and awaited during disconnect/shutdown. WebSocket ticket database work ends before accept; replay helpers use short-lived sessions.
- Chat and Ask Match release DB transactions before external moderation/provider waits. The simulator and commentary worker use labeled, short-lived sessions.
- Pool diagnostics now expose checkout/checkin counts, wait and hold times, timeouts, peak use, active checkout origins and request paths, plus WebSocket and listener counters. `/health/pool` is async and reads only in-memory counters.
- Pool limits remain 5 + 10. Raising the limit alone is not justified: the clean 25 and focused 50 runs reached the configured peak without timing out, while failed staged runs showed long-lived idle transactions. The exact path retaining those transactions is not yet confirmed, and the auth dependency commit did not resolve the staged failure.

## Regression checks

- Backend: full `pytest -v` with `KRIKBUZZ_TEST_POSTGRES_URL` pointed to the isolated local PostgreSQL cluster after the final auth change: **164 passed**, including the opt-in PostgreSQL integration tests; one existing Starlette/httpx deprecation warning.
- Frontend: `npm run lint` passed (ESLint and TypeScript); `npm run build` passed (Vite production build).
- Focused 1/10/25, focused 50, and staged failure outputs are retained as JSON under `results/`.

## Remaining work

1. Use the request-path and checkout-origin snapshots to capture the next failing run while the pool is saturated and identify why authenticated requests remain `idle in transaction`.
2. Fix the specific session/transaction lifetime issue without increasing pool limits arbitrarily.
3. Repeat the full 1/10/25/50 sequence, reconnect/API restart, concurrent chat, commentary-active, sustained 50-viewer and commentary-worker restart scenarios. Run the PostgreSQL interruption scenario only in the isolated cluster.
4. Claim 50-viewer success only after the full run has zero missing events, no unexpected server errors and stable sustained connections.

## Artifacts

- Harness and instructions: [`README.md`](README.md), [`phase14_load.py`](phase14_load.py).
- Latest clean staged 1/10/25 run: [`results/phase14_pool_25trace.json`](results/phase14_pool_25trace.json).
- Focused 50-viewer run: [`results/phase14_pool_trace.json`](results/phase14_pool_trace.json).
- Staged exhaustion evidence: [`results/phase14_pool_complete.json`](results/phase14_pool_complete.json), [`results/phase14_pool_fulltrace.json`](results/phase14_pool_fulltrace.json), [`results/phase14_pool_final.json`](results/phase14_pool_final.json).
