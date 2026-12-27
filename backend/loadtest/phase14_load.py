#!/usr/bin/env python3
"""Repeatable local load and recovery benchmark for Krikbuzz Live.

Requires a fresh, dedicated local PostgreSQL database whose name includes
`loadtest` or `phase14`. The harness starts the real API, simulator, and
commentary worker and writes a JSON report. It refuses non-local databases.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import platform
import random
import re
import signal
import statistics
import subprocess
import sys
import time
import uuid
from urllib.parse import urlencode
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
import sqlalchemy as sa
import websockets
from sqlalchemy.engine import make_url


BACKEND_DIR = Path(__file__).resolve().parents[1]
ROOT_DIR = BACKEND_DIR.parent
DEFAULT_OUTPUT = BACKEND_DIR / "loadtest" / "results" / "phase14_latest.json"
BUCKETS = ("0-5", "6-10", "11+")


def percentile(values: list[float], pct: float) -> float | None:
    if not values:
        return None
    ordered = sorted(values)
    index = max(0, min(len(ordered) - 1, int((len(ordered) - 1) * pct + 0.999999)))
    return round(ordered[index], 3)


def distribution(values: list[float]) -> dict[str, float | int | None]:
    return {
        "count": len(values),
        "median_ms": round(statistics.median(values), 3) if values else None,
        "p95_ms": percentile(values, 0.95),
        "p99_ms": percentile(values, 0.99),
        "max_ms": round(max(values), 3) if values else None,
    }


def iso_epoch(value: str | None) -> float | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


@dataclass
class Viewer:
    index: int
    username: str
    token: str
    start_seq: int = 0
    last_seq: int = 0
    seen: set[int] = field(default_factory=set)
    connection_attempts: int = 0
    successful_connections: int = 0
    reconnect_successes: int = 0
    failed_connections: int = 0
    unexpected_disconnects: int = 0
    intentional_disconnects: int = 0
    out_of_order: int = 0
    duplicates: int = 0
    replay_requests: int = 0
    recovered: set[int] = field(default_factory=set)
    live_latency_ms: list[float] = field(default_factory=list)
    windows: list[tuple[float, float]] = field(default_factory=list)
    arrivals: dict[int, float] = field(default_factory=dict)
    errors: Counter = field(default_factory=Counter)
    rest_latency_ms: list[float] = field(default_factory=list)


class Metrics:
    def __init__(self) -> None:
        self.statuses: Counter[str] = Counter()
        self.rest_ms: dict[str, list[float]] = {}
        self.ws_attempts = 0
        self.ws_successes = 0
        self.ws_failures = 0
        self.ws_closes = 0
        self.unexpected_ws_closes = 0
        self.intentional_ws_closes = 0

    def rest(self, path: str, status: int, elapsed_ms: float) -> None:
        self.statuses[str(status)] += 1
        self.rest_ms.setdefault(path, []).append(elapsed_ms)


class BackendDiagnosticsSampler:
    def __init__(self) -> None:
        self.samples: list[dict[str, Any]] = []
        self.stop = asyncio.Event()

    async def run(self, client: httpx.AsyncClient, metrics: Metrics) -> None:
        while not self.stop.is_set():
            try:
                response = await rest_request(client, metrics, "GET", "/health/pool")
                if response.status_code == 200:
                    self.samples.append(response.json())
            except httpx.HTTPError:
                pass
            try:
                await asyncio.wait_for(self.stop.wait(), timeout=5)
            except asyncio.TimeoutError:
                pass

    def summary(self) -> dict[str, Any]:
        pools = [sample["database_pool"] for sample in self.samples if sample.get("database_pool")]
        return {
            "sample_count": len(self.samples),
            "max_active_websocket_connections": max((sample.get("websocket_connections", 0) for sample in self.samples), default=0),
            "max_websocket_background_tasks": max((sample.get("websocket_background_tasks", 0) for sample in self.samples), default=0),
            "max_listener_reconnect_count": max((sample.get("notification_listener_reconnect_count", 0) for sample in self.samples), default=0),
            "max_notification_catch_up_runs": max((sample.get("notification_catch_up_runs", 0) for sample in self.samples), default=0),
            "max_pool_checked_out": max((pool.get("checked_out", 0) for pool in pools), default=0),
            "max_pool_peak_checked_out": max((pool.get("peak_checked_out", 0) for pool in pools), default=0),
            "max_pool_timeout_count": max((pool.get("pool_timeout_count", 0) for pool in pools), default=0),
            "max_checkout_wait_ms": max((pool.get("max_checkout_wait_ms", 0) for pool in pools), default=0),
            "max_connection_hold_ms": max((pool.get("max_connection_hold_ms", 0) for pool in pools), default=0),
            "recent_samples": self.samples[-20:],
        }


class PostgresActivitySampler:
    def __init__(self, database_url: str) -> None:
        self.engine = sa.create_engine(
            database_url,
            pool_size=1,
            max_overflow=0,
            pool_pre_ping=True,
            connect_args={"application_name": "krikbuzz-phase14-monitor"},
        )
        self.samples: list[dict[str, Any]] = []
        self.errors = 0
        self.stop = asyncio.Event()

    def sample(self) -> list[dict[str, Any]]:
        with self.engine.connect() as connection:
            rows = connection.execute(sa.text("""
                SELECT application_name, state, coalesce(wait_event_type, ''), coalesce(wait_event, ''),
                       count(*), coalesce(max(extract(epoch FROM (clock_timestamp()-xact_start))*1000), 0)
                FROM pg_stat_activity
                WHERE datname=current_database() AND application_name LIKE 'krikbuzz-%'
                GROUP BY application_name, state, coalesce(wait_event_type, ''), coalesce(wait_event, '')
                ORDER BY application_name, state
            """)).all()
        return [
            {"application_name": row[0], "state": row[1], "wait_event_type": row[2],
             "wait_event": row[3], "connections": row[4], "max_transaction_age_ms": round(float(row[5]), 3)}
            for row in rows
        ]

    async def run(self) -> None:
        while not self.stop.is_set():
            try:
                rows = await asyncio.to_thread(self.sample)
                self.samples.append({"sampled_at_epoch": time.time(), "processes": rows})
            except sa.exc.SQLAlchemyError:
                self.errors += 1
            try:
                await asyncio.wait_for(self.stop.wait(), timeout=2)
            except asyncio.TimeoutError:
                pass

    def summary(self) -> dict[str, Any]:
        return {"sample_count": len(self.samples), "sample_errors": self.errors, "recent_samples": self.samples[-30:]}

    def close(self) -> None:
        self.engine.dispose()


class Services:
    def __init__(self, env: dict[str, str], api_url: str, workers: int, log_dir: Path) -> None:
        self.env = env
        self.api_url = api_url.rstrip("/")
        parsed = httpx.URL(self.api_url)
        ws_scheme = "wss" if parsed.scheme == "https" else "ws"
        self.ws_url = f"{ws_scheme}://{parsed.host}:{parsed.port or (443 if ws_scheme == 'wss' else 80)}/ws"
        self.workers = workers
        self.log_dir = log_dir
        self.api: subprocess.Popen | None = None
        self.simulator: subprocess.Popen | None = None
        self.commentary: subprocess.Popen | None = None
        self.log_handles: list[Any] = []

    def _spawn(self, name: str, args: list[str]) -> subprocess.Popen:
        handle = (self.log_dir / f"{name}.log").open("a", encoding="utf-8")
        self.log_handles.append(handle)
        return subprocess.Popen(
            args,
            cwd=BACKEND_DIR,
            env=self.env,
            stdin=subprocess.DEVNULL,
            stdout=handle,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )

    def start_api(self, port: int) -> None:
        self.api = self._spawn("api", [
            sys.executable, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1",
            "--port", str(port), "--workers", str(self.workers),
        ])

    def start_simulator(self) -> None:
        self.simulator = self._spawn("simulator", [sys.executable, "-m", "app.simulator", "run"])

    def start_commentary(self) -> None:
        self.commentary = self._spawn("commentary-worker", [sys.executable, "-m", "app.commentary_worker"])

    async def _stop(self, process: subprocess.Popen | None, timeout: float = 8) -> None:
        if process is None or process.poll() is not None:
            return
        try:
            os.killpg(process.pid, signal.SIGTERM)
        except ProcessLookupError:
            return
        try:
            await asyncio.wait_for(asyncio.to_thread(process.wait), timeout)
        except asyncio.TimeoutError:
            os.killpg(process.pid, signal.SIGKILL)
            await asyncio.to_thread(process.wait)

    async def restart_api(self, port: int, client: httpx.AsyncClient) -> None:
        await self._stop(self.api)
        self.start_api(port)
        await wait_for_ready(client, self.api_url)

    async def stop_commentary(self) -> None:
        await self._stop(self.commentary)
        self.commentary = None

    async def close(self) -> None:
        await self._stop(self.commentary)
        await self._stop(self.simulator)
        await self._stop(self.api)
        for handle in self.log_handles:
            handle.close()


class ResourceSampler:
    def __init__(self, services: Services, pgdata: Path | None) -> None:
        self.services = services
        self.pgdata = str(pgdata) if pgdata else ""
        self.samples: list[dict[str, float]] = []
        self.stop = asyncio.Event()

    @staticmethod
    def _read_processes() -> list[tuple[int, int, float, float, str]]:
        try:
            result = subprocess.run(
                ["ps", "-axo", "pid=,ppid=,%cpu=,rss=,command="],
                capture_output=True, text=True, timeout=2, check=False,
            )
        except (OSError, subprocess.TimeoutExpired):
            return []
        rows: list[tuple[int, int, float, float, str]] = []
        for line in result.stdout.splitlines():
            parts = line.strip().split(None, 4)
            if len(parts) != 5:
                continue
            try:
                rows.append((int(parts[0]), int(parts[1]), float(parts[2]), float(parts[3]), parts[4]))
            except ValueError:
                continue
        return rows

    async def run(self) -> None:
        while not self.stop.is_set():
            rows = await asyncio.to_thread(self._read_processes)
            roots = {
                process.pid for process in (self.services.api, self.services.simulator, self.services.commentary)
                if process is not None
            }
            children: set[int] = set(roots)
            changed = True
            while changed:
                changed = False
                for pid, ppid, _cpu, _rss, _command in rows:
                    if ppid in children and pid not in children:
                        children.add(pid)
                        changed = True
            if self.pgdata:
                children.update(pid for pid, _ppid, _cpu, _rss, command in rows if self.pgdata in command)
            selected = [row for row in rows if row[0] in children]
            if selected:
                self.samples.append({
                    "cpu_percent_sum": round(sum(row[2] for row in selected), 3),
                    "rss_mb_sum": round(sum(row[3] for row in selected) / 1024, 3),
                })
            try:
                await asyncio.wait_for(self.stop.wait(), timeout=5)
            except asyncio.TimeoutError:
                pass

    def summary(self) -> dict[str, Any]:
        return {
            "sample_count": len(self.samples),
            "max_cpu_percent_sum": max((x["cpu_percent_sum"] for x in self.samples), default=None),
            "average_cpu_percent_sum": round(statistics.mean(x["cpu_percent_sum"] for x in self.samples), 3) if self.samples else None,
            "max_rss_mb_sum": max((x["rss_mb_sum"] for x in self.samples), default=None),
        }


async def wait_for_ready(client: httpx.AsyncClient, api_url: str, timeout: float = 40) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            response = await client.get(f"{api_url}/health/ready", timeout=2)
            if response.status_code == 200:
                return
        except httpx.HTTPError:
            pass
        await asyncio.sleep(0.5)
    raise RuntimeError(f"API did not become ready at {api_url}")


async def rest_request(
    client: httpx.AsyncClient,
    metrics: Metrics,
    method: str,
    path: str,
    *,
    token: str | None = None,
    payload: dict[str, Any] | None = None,
) -> httpx.Response:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    started = time.perf_counter()
    try:
        url = f"{str(client.base_url).rstrip('/')}/{path.lstrip('/')}"
        response = await client.request(method, url, headers=headers, json=payload, timeout=12)
    except httpx.HTTPError:
        metrics.statuses["transport_error"] += 1
        raise
    metrics.rest(path, response.status_code, (time.perf_counter() - started) * 1000)
    return response


async def latest_ball_seq(client: httpx.AsyncClient, metrics: Metrics) -> int:
    response = await rest_request(client, metrics, "GET", "/matches/demo/balls?since=999999999999")
    response.raise_for_status()
    return int(response.json()["latest_seq"])


async def register_viewers(client: httpx.AsyncClient, metrics: Metrics, amount: int, prefix: str) -> list[Viewer]:
    run_id = uuid.uuid4().hex[:10]
    semaphore = asyncio.Semaphore(12)

    async def register(index: int) -> Viewer:
        username = f"{prefix}_{run_id}_{index:03d}"
        async with semaphore:
            response = await rest_request(
                client, metrics, "POST", "/auth/register",
                payload={"username": username, "email": f"{username}@loadtest.example", "password": "KrikbuzzLoadTest123!"},
            )
        if response.status_code != 201:
            raise RuntimeError(f"Load-test user registration failed with HTTP {response.status_code}: {response.text[:200]}")
        data = response.json()
        return Viewer(index=index, username=username, token=data["access_token"])

    return list(await asyncio.gather(*(register(index) for index in range(amount))))


async def get_ticket(client: httpx.AsyncClient, metrics: Metrics, viewer: Viewer) -> str:
    response = await rest_request(client, metrics, "POST", "/auth/ws-ticket", token=viewer.token)
    response.raise_for_status()
    return str(response.json()["ticket"])


def note_event(viewer: Viewer, event: dict[str, Any], received_at: float, replay_cutoff: int) -> None:
    if event.get("type") != "ball":
        return
    seq = int(event["seq"])
    viewer.arrivals.setdefault(seq, received_at)
    if seq in viewer.seen:
        viewer.duplicates += 1
    if viewer.last_seq and seq < viewer.last_seq:
        viewer.out_of_order += 1
    viewer.seen.add(seq)
    viewer.last_seq = max(viewer.last_seq, seq)
    timestamp = iso_epoch(event.get("timestamp"))
    if timestamp is not None and seq > replay_cutoff:
        viewer.live_latency_ms.append(max(0.0, (received_at - timestamp) * 1000))


async def viewer_loop(
    viewer: Viewer,
    client: httpx.AsyncClient,
    metrics: Metrics,
    services: Services,
    *,
    stop_at: float,
    periodic_reconnect: bool,
    reconnect_interval: tuple[float, float],
) -> None:
    connected_once = False
    while time.monotonic() < stop_at:
        since = viewer.last_seq or viewer.start_seq
        opened = None
        ticket: str | None = None
        try:
            ticket = await get_ticket(client, metrics, viewer)
        except Exception as exc:
            viewer.errors[type(exc).__name__] += 1
            viewer.failed_connections += 1
            metrics.ws_failures += 1
            await asyncio.sleep(0.75)
            continue
        viewer.connection_attempts += 1
        metrics.ws_attempts += 1
        try:
            live_cutoff = await latest_ball_seq(client, metrics)
            ws_url = f"{services.ws_url}?{urlencode({'matchId': 'demo', 'since': since})}"
            async with websockets.connect(
                ws_url,
                subprotocols=["krikbuzz-live-v1", f"krikbuzz-ticket.{ticket}"],
                origin="http://localhost:3000",
                open_timeout=8,
                close_timeout=2,
                ping_interval=20,
                ping_timeout=20,
                max_queue=64,
                proxy=None,
            ) as websocket:
                opened = time.time()
                viewer.successful_connections += 1
                metrics.ws_successes += 1
                if connected_once:
                    viewer.reconnect_successes += 1
                connected_once = True
                session_deadline = time.monotonic() + random.uniform(*reconnect_interval) if periodic_reconnect else stop_at
                while time.monotonic() < stop_at and time.monotonic() < session_deadline:
                    try:
                        raw = await asyncio.wait_for(websocket.recv(), timeout=0.75)
                    except asyncio.TimeoutError:
                        continue
                    event = json.loads(raw)
                    note_event(viewer, event, time.time(), live_cutoff)
                viewer.windows.append((opened, time.time()))
                opened = None
                if periodic_reconnect and time.monotonic() < stop_at:
                    viewer.intentional_disconnects += 1
                    metrics.intentional_ws_closes += 1
                    await websocket.close(code=1000, reason="scheduled load-test reconnect")
                    await asyncio.sleep(random.uniform(0.15, 0.65))
        except (websockets.exceptions.WebSocketException, OSError, asyncio.TimeoutError, httpx.HTTPError) as exc:
            if opened is not None:
                viewer.windows.append((opened, time.time()))
                opened = None
            viewer.errors[type(exc).__name__] += 1
            if time.monotonic() < stop_at:
                viewer.unexpected_disconnects += 1
                viewer.failed_connections += 1
                metrics.ws_failures += 1
                metrics.unexpected_ws_closes += 1
                await asyncio.sleep(0.5)
        except Exception as exc:
            if opened is not None:
                viewer.windows.append((opened, time.time()))
                opened = None
            viewer.errors[type(exc).__name__] += 1
            if time.monotonic() < stop_at:
                viewer.unexpected_disconnects += 1
                metrics.unexpected_ws_closes += 1
                await asyncio.sleep(0.5)

        finally:
            if opened is not None:
                viewer.windows.append((opened, time.time()))


async def replay_missing(
    viewer: Viewer,
    client: httpx.AsyncClient,
    metrics: Metrics,
    expected: set[int],
) -> None:
    missing = expected - viewer.seen
    while missing:
        since = min(missing) - 1
        response = await rest_request(
            client, metrics, "GET", f"/matches/demo/balls?since={since}&limit=500", token=viewer.token
        )
        response.raise_for_status()
        viewer.replay_requests += 1
        payload = response.json()
        replay_balls = payload["balls"]
        if not replay_balls:
            break
        sequences = [int(ball["seq"]) for ball in replay_balls]
        if sequences != sorted(sequences):
            viewer.out_of_order += 1
        for ball in replay_balls:
            seq = int(ball["seq"])
            if seq in missing:
                viewer.recovered.add(seq)
                viewer.seen.add(seq)
        missing = expected - viewer.seen
        if payload["has_more"] and payload["next_since"] is not None:
            # Continue through the page cursor without requesting old pages.
            page_since = int(payload["next_since"])
            while payload["has_more"]:
                response = await rest_request(
                    client, metrics, "GET", f"/matches/demo/balls?since={page_since}&limit=500", token=viewer.token
                )
                response.raise_for_status()
                viewer.replay_requests += 1
                payload = response.json()
                for ball in payload["balls"]:
                    seq = int(ball["seq"])
                    if seq in missing:
                        viewer.recovered.add(seq)
                        viewer.seen.add(seq)
                missing = expected - viewer.seen
                if payload["next_since"] is not None:
                    page_since = int(payload["next_since"])


async def run_scenario(
    name: str,
    amount: int,
    duration: float,
    viewers: list[Viewer],
    client: httpx.AsyncClient,
    metrics: Metrics,
    services: Services,
    *,
    periodic_reconnect: bool = False,
    chat_activity: bool = False,
    restart_api: bool = False,
    api_port: int,
) -> dict[str, Any]:
    start_seq = await latest_ball_seq(client, metrics)
    current = viewers[:amount]
    for viewer in current:
        viewer.start_seq = start_seq
        viewer.last_seq = start_seq
        viewer.windows.clear()
        viewer.arrivals.clear()
        viewer.errors.clear()
        viewer.seen.clear()
        viewer.recovered.clear()
        viewer.live_latency_ms.clear()
        viewer.out_of_order = viewer.duplicates = 0
        viewer.connection_attempts = viewer.successful_connections = viewer.reconnect_successes = 0
        viewer.failed_connections = viewer.unexpected_disconnects = viewer.intentional_disconnects = 0
        viewer.replay_requests = 0

    stop_at = time.monotonic() + duration
    tasks = [asyncio.create_task(viewer_loop(
        viewer, client, metrics, services, stop_at=stop_at, periodic_reconnect=periodic_reconnect,
        reconnect_interval=(15, 23),
    )) for viewer in current]
    chat_stop = asyncio.Event()
    chat_posts = 0

    async def chat_loop(viewer: Viewer) -> None:
        nonlocal chat_posts
        while time.monotonic() < stop_at and not chat_stop.is_set():
            await asyncio.sleep(random.uniform(28, 42))
            if time.monotonic() >= stop_at or chat_stop.is_set():
                break
            response = await rest_request(
                client, metrics, "POST", "/matches/demo/chat", token=viewer.token,
                payload={"text": f"Good over, nice running from viewer {viewer.index}."},
            )
            if response.status_code == 201:
                chat_posts += 1

    prediction_posts = 0

    async def predict():
        nonlocal prediction_posts
        while time.monotonic() < stop_at:
            markets = await rest_request(client, metrics, "GET", "/matches/demo/predictions/markets")
            markets.raise_for_status()
            market = next((m for m in markets.json() if m["status"] == "open"), None)
            if market:
                replies = await asyncio.gather(*(rest_request(
                    client, metrics, "POST", "/matches/demo/predictions", token=v.token,
                    payload={"innings": market["innings_id"], "over": market["over_number"], "bucket": BUCKETS[v.index % 3]},
                ) for v in current))
                prediction_posts += sum(r.status_code == 201 for r in replies)
                if prediction_posts:
                    return
            await asyncio.sleep(.5)

    chat_tasks = [asyncio.create_task(chat_loop(viewer)) for viewer in current] if chat_activity else []
    if chat_activity:
        chat_tasks.append(asyncio.create_task(predict()))
    restart_task: asyncio.Task | None = None
    if restart_api:
        async def restart_mid_scenario() -> None:
            await asyncio.sleep(duration / 2)
            await services.restart_api(api_port, client)
        restart_task = asyncio.create_task(restart_mid_scenario())

    owned = tasks + chat_tasks + ([restart_task] if restart_task else [])
    try:
        await asyncio.gather(*tasks)
        if restart_task:
            await restart_task
        for task in chat_tasks:
            if task.done():
                task.result()
    finally:
        chat_stop.set()
        for task in owned:
            if not task.done():
                task.cancel()
        await asyncio.gather(*owned, return_exceptions=True)

    deadline = time.monotonic() + 5
    while True:
        response = await rest_request(client, metrics, "GET", "/health/pool")
        response.raise_for_status()
        baseline = response.json()
        if not (baseline["database_pool"]["checked_out"] or baseline["websocket_connections"]
                or baseline["websocket_background_tasks"] or baseline["active_database_operations"]):
            break
        if time.monotonic() >= deadline:
            raise RuntimeError(f"Stage {name} failed to release database or websocket capacity")
        await asyncio.sleep(.05)

    final_seq = await latest_ball_seq(client, metrics)
    times = await persisted_sequences(client, start_seq, final_seq)
    expected = set(times)
    late_or_missing = 0
    eligible = 0
    for viewer in current:
        for seq, timestamp in times.items():
            # A viewer has the full delivery deadline if it remains connected
            # throughout the second following the persisted ball timestamp.
            if any(start <= timestamp and timestamp + 1 <= end for start, end in viewer.windows):
                eligible += 1
                received = viewer.arrivals.get(seq)
                if received is None or received - timestamp > 1:
                    late_or_missing += 1
    await asyncio.gather(*(replay_missing(viewer, client, metrics, expected) for viewer in current))
    missing = sum(len(expected - viewer.seen) for viewer in current)
    latency = [sample for viewer in current for sample in viewer.live_latency_ms]
    connection_attempts = sum(viewer.connection_attempts for viewer in current)
    connection_successes = sum(viewer.successful_connections for viewer in current)
    reconnect_attempts = max(0, connection_attempts - amount)
    reconnect_successes = sum(viewer.reconnect_successes for viewer in current)
    return {
        "name": name,
        "clients": amount,
        "duration_seconds": round(duration, 2),
        "start_seq": start_seq,
        "end_seq": final_seq,
        "persisted_balls_during_scenario": len(expected),
        "connection_attempts": connection_attempts,
        "successful_connections": connection_successes,
        "connection_success_rate_percent": round(connection_successes * 100 / connection_attempts, 3) if connection_attempts else 0,
        "failed_connections": sum(viewer.failed_connections for viewer in current),
        "intentional_disconnects": sum(viewer.intentional_disconnects for viewer in current),
        "unexpected_disconnects": sum(viewer.unexpected_disconnects for viewer in current),
        "reconnect_attempts": reconnect_attempts,
        "reconnect_successes": reconnect_successes,
        "reconnect_success_rate_percent": round(reconnect_successes * 100 / reconnect_attempts, 3) if reconnect_attempts else None,
        "ball_delivery_latency": distribution(latency),
        "ball_events_received_after_replay": sum(len(viewer.seen) for viewer in current),
        "out_of_order_events": sum(viewer.out_of_order for viewer in current),
        "duplicate_events": sum(viewer.duplicates for viewer in current),
        "missing_events_after_replay": missing,
        "recovered_events_by_rest_replay": sum(len(viewer.recovered) for viewer in current),
        "replay_complete": missing == 0,
        "replay_requests": sum(viewer.replay_requests for viewer in current),
        "chat_posts": chat_posts,
        "prediction_posts": prediction_posts,
        "baseline": baseline,
        "viewers_connected": sum(bool(v.windows) for v in current),
        "viewer_errors": dict(sum((v.errors for v in current), Counter())),
        "live_deliveries_expected": eligible,
        "live_deliveries_late_or_missing": late_or_missing,
        "api_restart_injected": restart_api,
    }


async def persisted_sequences(client: httpx.AsyncClient, since: int, latest: int) -> dict[int, float]:
    sequences = {}
    cursor = since
    while cursor < latest:
        url = f"{str(client.base_url).rstrip('/')}/matches/demo/balls?since={cursor}&limit=500"
        response = await client.get(url, timeout=12)
        response.raise_for_status()
        data = response.json()
        page = data["balls"]
        sequences.update({int(ball["seq"]): iso_epoch(ball["occurred_at"]) for ball in page if int(ball["seq"]) <= latest})
        if not page or data["next_since"] is None:
            break
        cursor = int(data["next_since"])
    return sequences


def prepare_database(database_url: str) -> dict[str, Any]:
    url = make_url(database_url)
    if url.get_backend_name() != "postgresql" or url.host not in {"localhost", "127.0.0.1", "::1"}:
        raise RuntimeError("Refusing load test: DATABASE_URL must target local PostgreSQL")
    database_name = url.database or ""
    if "loadtest" not in database_name.casefold() and "phase14" not in database_name.casefold():
        raise RuntimeError("Refusing load test: database name must include 'loadtest' or 'phase14'")
    engine = sa.create_engine(database_url, pool_pre_ping=True)
    try:
        inspector = sa.inspect(engine)
        tables = set(inspector.get_table_names())
        for table in ("matches", "users", "balls", "chat_messages", "predictions"):
            if table in tables:
                with engine.connect() as connection:
                    if connection.execute(sa.text(f"SELECT count(*) FROM {table}")).scalar_one():
                        raise RuntimeError(f"Refusing load test: isolated database already contains rows in {table}")
        with engine.connect() as connection:
            max_connections = int(connection.execute(sa.text("SHOW max_connections")).scalar_one())
            shared_buffers = str(connection.execute(sa.text("SHOW shared_buffers")).scalar_one())
            version = str(connection.execute(sa.text("SELECT version()")).scalar_one())
        return {"database_name": database_name, "database_host": url.host, "max_connections": max_connections,
                "shared_buffers": shared_buffers, "postgres_version": version}
    finally:
        engine.dispose()


def run_setup_command(env: dict[str, str], *args: str) -> None:
    result = subprocess.run(args, cwd=BACKEND_DIR, env=env, text=True, capture_output=True, timeout=120)
    if result.returncode != 0:
        raise RuntimeError(f"Command failed ({result.returncode}): {' '.join(args)}\n{result.stdout[-1200:]}\n{result.stderr[-1200:]}")


def database_audit(database_url: str, match_id: str, api_workers: int) -> dict[str, Any]:
    engine = sa.create_engine(database_url, pool_pre_ping=True)
    try:
        with engine.connect() as db:
            ball_rows = db.execute(sa.text("SELECT seq FROM balls WHERE match_id=:id ORDER BY seq"), {"id": match_id}).scalars().all()
            missing_commentary = db.execute(sa.text("""
                SELECT count(*) FROM balls b LEFT JOIN ai_commentary c ON c.ball_id=b.id
                WHERE b.match_id=:id AND c.id IS NULL
            """), {"id": match_id}).scalar_one()
            duplicate_commentary = db.execute(sa.text("""
                SELECT count(*) FROM (SELECT ball_id FROM ai_commentary WHERE match_id=:id AND ball_id IS NOT NULL
                    GROUP BY ball_id HAVING count(*) > 1) d
            """), {"id": match_id}).scalar_one()
            commentary_stats = db.execute(sa.text("""
                SELECT count(*), count(*) FILTER (WHERE generation_status='completed'),
                       count(*) FILTER (WHERE provider='deterministic'), coalesce(sum(greatest(attempt_count-1,0)),0)
                FROM ai_commentary WHERE match_id=:id
            """), {"id": match_id}).one()
            delays = db.execute(sa.text("""
                SELECT extract(epoch FROM (c.updated_at-b.occurred_at))*1000
                FROM balls b JOIN ai_commentary c ON c.ball_id=b.id
                WHERE b.match_id=:id AND c.generation_status='completed'
            """), {"id": match_id}).scalars().all()
            duplicate_predictions = db.execute(sa.text("""
                SELECT count(*) FROM (SELECT user_id,match_id,innings_id,over_number FROM predictions
                    WHERE match_id=:id GROUP BY user_id,match_id,innings_id,over_number HAVING count(*)>1) d
            """), {"id": match_id}).scalar_one()
            prediction_stats = db.execute(sa.text("""
                SELECT count(*), count(*) FILTER (WHERE settlement_status='settled')
                FROM predictions WHERE match_id=:id
            """), {"id": match_id}).one()
            chat_sequences = db.execute(sa.text(
                "SELECT chat_seq FROM chat_messages WHERE match_id=:id ORDER BY chat_seq"
            ), {"id": match_id}).scalars().all()
            pg_connections = db.execute(sa.text("""
                SELECT count(*), count(*) FILTER (WHERE state='active'), count(*) FILTER (WHERE state='idle')
                FROM pg_stat_activity WHERE datname=current_database()
            """)).one()
            settings = {name: str(db.execute(sa.text(f"SHOW {name}")).scalar_one()) for name in ("work_mem", "effective_cache_size")}
        return {
            "persisted_ball_count": len(ball_rows),
            "ball_sequences_monotonic": all(a < b for a, b in zip(ball_rows, ball_rows[1:])),
            "ball_sequence_count_unique": len(set(ball_rows)) == len(ball_rows),
            "commentary_rows": commentary_stats[0],
            "completed_commentary_rows": commentary_stats[1],
            "deterministic_commentary_rows": commentary_stats[2],
            "commentary_retries_total": int(commentary_stats[3]),
            "missing_commentary_results": int(missing_commentary),
            "duplicate_commentary_balls": int(duplicate_commentary),
            "commentary_completion_percent": round(commentary_stats[1] * 100 / commentary_stats[0], 3) if commentary_stats[0] else 100,
            "commentary_persist_delay": distribution([float(x) for x in delays if x is not None]),
            "duplicate_prediction_groups": int(duplicate_predictions),
            "prediction_rows": int(prediction_stats[0]),
            "settled_prediction_rows": int(prediction_stats[1]),
            "chat_rows": len(chat_sequences),
            "chat_sequence_count_unique": len(set(chat_sequences)) == len(chat_sequences),
            "chat_sequences_monotonic": all(a < b for a, b in zip(chat_sequences, chat_sequences[1:])),
            "postgres_connections": {
                "total": pg_connections[0], "active": pg_connections[1], "idle": pg_connections[2],
                "max_connections": max_connections_from_url(database_url),
                "configured_app_pool_capacity": (api_workers + 2) * 15,
                "estimated_pool_utilization_percent": round(pg_connections[0] * 100 / ((api_workers + 2) * 15), 3),
            },
            "postgres_settings": settings,
        }
    finally:
        engine.dispose()


def max_connections_from_url(database_url: str) -> int:
    engine = sa.create_engine(database_url, pool_pre_ping=True)
    try:
        with engine.connect() as db:
            return int(db.execute(sa.text("SHOW max_connections")).scalar_one())
    finally:
        engine.dispose()


def process_log_audit(log_dir: Path) -> dict[str, Any]:
    entries: dict[str, Any] = {}
    for path in log_dir.glob("*.log"):
        try:
            content = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            continue
        entries[path.name] = {
            "error_lines": sum(1 for line in content.splitlines() if '"level":"ERROR"' in line or '"level": "ERROR"' in line),
            "database_error_lines": sum(1 for line in content.splitlines() if any(
                word in line for word in ("OperationalError", "connection is bad", "connection refused", "deadlock detected")
            )),
        }
    return entries


def provider_latency_audit(log_dir: Path) -> dict[str, Any]:
    latencies: list[float] = []
    outcomes: Counter[str] = Counter()
    pattern = re.compile(r"elapsed_ms=([0-9.]+) outcome=(success|failure)")
    path = log_dir / "commentary-worker.log"
    if path.exists():
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            match = pattern.search(line)
            if match:
                latencies.append(float(match.group(1)))
                outcomes[match.group(2)] += 1
    return {
        "latency_ms": distribution(latencies),
        "outcomes": dict(outcomes),
        "measured": bool(latencies),
        "note": None if latencies else "No external commentary provider was configured; deterministic mode has no provider request latency.",
    }


def commentary_gap_count(database_url: str) -> int:
    engine = sa.create_engine(database_url, pool_pre_ping=True)
    try:
        with engine.connect() as db:
            return int(db.execute(sa.text("""
                SELECT count(*) FROM balls b
                JOIN matches m ON m.id=b.match_id
                LEFT JOIN ai_commentary c ON c.ball_id=b.id AND c.generation_status='completed'
                WHERE m.slug='demo' AND c.id IS NULL
            """)).scalar_one())
    finally:
        engine.dispose()


async def wait_commentary_caught_up(database_url: str, timeout: float = 40) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if await asyncio.to_thread(commentary_gap_count, database_url) == 0:
                return True
        except sa.exc.SQLAlchemyError:
            pass
        await asyncio.sleep(1)
    return False


async def run_database_interruption(pgdata: Path, pg_ctl: str, client: httpx.AsyncClient, metrics: Metrics,
                                    viewers: list[Viewer], services: Services, database_url: str) -> dict[str, Any]:
    before = await latest_ball_seq(client, metrics)
    started = time.monotonic()
    stop = subprocess.run([pg_ctl, "-D", str(pgdata), "-m", "fast", "-w", "stop"], capture_output=True, text=True, timeout=20)
    if stop.returncode != 0:
        raise RuntimeError(f"Could not stop isolated test PostgreSQL: {stop.stderr[-500:]}")
    await asyncio.sleep(5)
    start = subprocess.run([pg_ctl, "-D", str(pgdata), "-l", str(pgdata / "phase14-restart.log"),
                            "-o", "-p 55432 -h 127.0.0.1", "-w", "start"], capture_output=True, text=True, timeout=30)
    if start.returncode != 0:
        raise RuntimeError(f"Could not restart isolated test PostgreSQL: {start.stderr[-500:]}")
    await wait_for_ready(client, services.api_url, timeout=45)
    recovered = await wait_commentary_caught_up(database_url, timeout=60)
    after = await latest_ball_seq(client, metrics)
    return {"name": "isolated_postgresql_interruption", "duration_seconds": round(time.monotonic() - started, 2),
            "interruption_seconds": 5, "ball_seq_before": before, "ball_seq_after": after,
            "api_ready_after_restart": True, "commentary_caught_up": recovered}


async def main_async(args: argparse.Namespace) -> dict[str, Any]:
    database_url = os.environ.get("DATABASE_URL", "")
    if not database_url:
        raise RuntimeError("Set DATABASE_URL to a fresh dedicated local PostgreSQL database")
    database_info = prepare_database(database_url)
    env = os.environ.copy()
    env.update({
        "APP_ENV": "test",
        "API_PREFIX": "/api",
        "ALLOWED_ORIGINS": '["http://localhost:3000"]',
        "JWT_SECRET_KEY": env.get("JWT_SECRET_KEY") or ("phase14-load-secret-" + uuid.uuid4().hex * 2),
        "ADMIN_EMAIL": env.get("ADMIN_EMAIL", "phase14-admin@loadtest.example"),
        "ACCESS_TOKEN_EXPIRE_MINUTES": str(max(15, int((args.sustained_seconds + args.duration_seconds * 8) / 60) + 10)),
        "AI_PROVIDER": "none",
        "MODERATION_PROVIDER": "none",
        "AI_COMMENTARY_POLL_SECONDS": "0.25",
        "AI_COMMENTARY_CONCURRENCY": env.get("AI_COMMENTARY_CONCURRENCY", "4"),
    })
    output_path = Path(args.output).resolve()
    output_path.parent.mkdir(parents=True, exist_ok=True)
    run_id = datetime.utcnow().strftime("%Y%m%dT%H%M%SZ") + "_" + uuid.uuid4().hex[:6]
    log_dir = output_path.parent / "logs" / run_id
    log_dir.mkdir(parents=True, exist_ok=True)
    port = args.api_port
    api_url = f"http://127.0.0.1:{port}/api"
    services = Services(env, api_url, args.api_workers, log_dir)
    metrics = Metrics()
    resources = ResourceSampler(services, Path(args.pgdata) if args.pgdata else None)
    resource_task: asyncio.Task | None = None
    diagnostics_task: asyncio.Task | None = None
    diagnostics_sampler = BackendDiagnosticsSampler()
    postgres_sampler = PostgresActivitySampler(database_url)
    postgres_sampler_task: asyncio.Task | None = None
    results: list[dict[str, Any]] = []
    failure_results: list[dict[str, Any]] = []
    viewers: list[Viewer] = []
    correctness: dict[str, Any] = {}
    try:
        run_setup_command(env, sys.executable, "-m", "alembic", "upgrade", "head")
        run_setup_command(env, sys.executable, "-m", "app.simulator", "init-demo")
        services.start_api(port)
        async with httpx.AsyncClient(base_url=api_url, limits=httpx.Limits(max_connections=250, max_keepalive_connections=100)) as client:
            await wait_for_ready(client, api_url)
            resource_task = asyncio.create_task(resources.run())
            health = await rest_request(client, metrics, "GET", "/health")
            health.raise_for_status()
            unauthorized = await rest_request(client, metrics, "GET", "/auth/me")
            diagnostics_task = asyncio.create_task(diagnostics_sampler.run(client, metrics))
            postgres_sampler_task = asyncio.create_task(postgres_sampler.run())
            fan = (await register_viewers(client, metrics, args.clients, "phase14"))
            rate_viewer = (await register_viewers(client, metrics, 1, "phase14rate"))[0]
            viewers = fan
            unauthorized_sim = await rest_request(client, metrics, "POST", "/matches/demo/simulate", token=fan[0].token)
            correctness["unauthorized_me_status"] = unauthorized.status_code
            correctness["fan_simulator_control_status"] = unauthorized_sim.status_code
            if unauthorized.status_code != 401 or unauthorized_sim.status_code != 403:
                raise RuntimeError("Authentication/authorization preflight failed")

            detail = (await rest_request(client, metrics, "GET", "/matches/demo")).json()
            innings = detail.get("current_innings")
            market_response = await rest_request(client, metrics, "GET", "/matches/demo/predictions/markets")
            market_response.raise_for_status()
            open_markets = [item for item in market_response.json() if item["status"] == "open"]
            if not innings or not open_markets:
                raise RuntimeError("Fresh demo match did not expose an open market for prediction concurrency test")
            market = open_markets[0]
            pred_responses = await asyncio.gather(*(
                rest_request(client, metrics, "POST", "/matches/demo/predictions", token=viewer.token,
                             payload={"innings_id": innings["id"], "over_number": market["over_number"],
                                      "bucket": BUCKETS[viewer.index % len(BUCKETS)]})
                for viewer in fan
            ))
            pred_accepted = sum(response.status_code == 201 for response in pred_responses)
            duplicates = await asyncio.gather(*(
                rest_request(client, metrics, "POST", "/matches/demo/predictions", token=viewer.token,
                             payload={"innings_id": innings["id"], "over_number": market["over_number"],
                                      "bucket": BUCKETS[viewer.index % len(BUCKETS)]})
                for viewer, response in zip(fan, pred_responses) if response.status_code == 201
            ))
            correctness["predictions_submitted_before_simulator"] = pred_accepted
            correctness["duplicate_prediction_status_409"] = sum(response.status_code == 409 for response in duplicates)
            correctness["predictions_all_accepted"] = pred_accepted == len(fan)
            correctness["duplicate_prediction_rejected"] = len(duplicates) == pred_accepted and all(
                response.status_code == 409 for response in duplicates
            )

            services.start_commentary()
            services.start_simulator()
            await asyncio.sleep(2)
            short = args.duration_seconds
            scenario_specs = [
                ("baseline_1_viewer", 1, False, False, False),
                ("10_viewers", min(10, args.clients), False, False, False),
                ("25_viewers", min(25, args.clients), False, False, False),
                ("50_viewers", args.clients, False, False, False),
                ("50_periodic_reconnects_api_restart", args.clients, True, False, True),
                ("50_concurrent_chat", args.clients, False, True, False),
                ("50_commentary_active", args.clients, False, False, False),
            ]
            if args.through_25:
                scenario_specs = scenario_specs[:3]
            elif args.from_50:
                scenario_specs = [scenario_specs[3]]
            for name, count, reconnect, chat, restart_api in scenario_specs:
                async with httpx.AsyncClient(base_url=api_url) as stage_client:
                    result = await run_scenario(
                        name, count, max(60, short) if count >= 50 else short, fan, stage_client, metrics, services,
                        periodic_reconnect=reconnect, chat_activity=chat, restart_api=restart_api, api_port=port,
                    )
                results.append(result)
                print(name, result["viewers_connected"], result["ball_delivery_latency"], flush=True)

            if not args.through_25 and not args.from_50:
                async with httpx.AsyncClient(base_url=api_url) as stage_client:
                    results.append(await run_scenario(
                        "50_sustained", args.clients, args.sustained_seconds, fan, stage_client, metrics, services,
                        periodic_reconnect=False, chat_activity=False, api_port=port,
                    ))

            # Exercise normal chat at a safe rate, then one explicit controlled rate-limit check.
            if not args.through_25 and not args.from_50:
                statuses: list[int] = []
                for index in range(6):
                    response = await rest_request(client, metrics, "POST", "/matches/demo/chat", token=rate_viewer.token,
                                                  payload={"text": f"Rate check message {index} for a controlled test."})
                    statuses.append(response.status_code)
                correctness["chat_rate_limit_statuses"] = statuses
                correctness["chat_rate_limit_pass"] = statuses == [201, 201, 201, 201, 201, 429]

            # Stop the durable worker while real deliveries continue, then recover the backlog.
            if not args.through_25 and not args.from_50:
                pre_worker_stop_seq = await latest_ball_seq(client, metrics)
                await services.stop_commentary()
                await asyncio.sleep(10)
                post_worker_stop_seq = await latest_ball_seq(client, metrics)
                services.start_commentary()
                worker_recovered = await wait_commentary_caught_up(database_url, timeout=60)
                failure_results.append({
                    "name": "commentary_worker_stop_restart",
                    "simulator_continued_during_worker_stop": post_worker_stop_seq > pre_worker_stop_seq,
                    "balls_accumulated": post_worker_stop_seq - pre_worker_stop_seq,
                    "commentary_caught_up_after_restart": worker_recovered,
                })

            if args.interrupt_postgres and not args.through_25 and not args.from_50:
                if not args.pgdata:
                    raise RuntimeError("--interrupt-postgres requires --pgdata pointing to the isolated test cluster")
                failure_results.append(await run_database_interruption(
                    Path(args.pgdata), args.pg_ctl, client, metrics, fan, services, database_url,
                ))

            # Drain any final worker backlog and audit committed rows directly.
            commentary_caught_up = await wait_commentary_caught_up(database_url, timeout=60)
            detail_response = await rest_request(client, metrics, "GET", "/matches/demo")
            match_id = detail_response.json()["id"]
            audit = database_audit(database_url, match_id, args.api_workers)
            correctness.update(audit)
            correctness["commentary_caught_up"] = commentary_caught_up
            correctness["api_restart_reconnects_observed"] = (
                any(item["name"] == "50_periodic_reconnects_api_restart" and item["reconnect_successes"] > 0 for item in results)
            )
            correctness["overall_replay_complete"] = all(item["replay_complete"] for item in results)

            status_counts = dict(metrics.statuses)
            unexpected_5xx = sum(count for status_code, count in status_counts.items()
                                 if status_code.isdigit() and int(status_code) >= 500)
            correctness["http_5xx_count"] = unexpected_5xx
            report = {
                "report": "Krikbuzz Live Phase 14 load and reliability benchmark",
                "generated_at_utc": datetime.utcnow().isoformat(timespec="seconds") + "Z",
                "environment": {
                    "platform": platform.platform(),
                    "architecture": platform.machine(),
                    "processor_description": platform.processor() or "not exposed by platform API",
                    "python": platform.python_version(),
                    "logical_cpu_count": os.cpu_count(),
                    "physical_memory_bytes": (os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE"))
                    if hasattr(os, "sysconf") else None,
                    "database": database_info,
                    "api_workers": args.api_workers,
                    "database_pool_size": env.get("DATABASE_POOL_SIZE", "5"),
                    "database_max_overflow": env.get("DATABASE_MAX_OVERFLOW", "10"),
                    "database_pool_timeout_seconds": env.get("DATABASE_POOL_TIMEOUT_SECONDS", "30"),
                    "api_url": api_url,
                    "client_count_max": args.clients,
                    "scenario_duration_seconds": short,
                    "sustained_duration_seconds": args.sustained_seconds,
                    "simulator_delivery_interval_seconds": 3,
                    "commentary_provider": env.get("AI_PROVIDER", "none"),
                },
                "scenarios": results,
                "failure_tests": failure_results,
                "rest_latency_by_endpoint": {path: distribution(values) for path, values in metrics.rest_ms.items()},
                "http_status_counts": status_counts,
                "backend_resources": resources.summary(),
                "runtime_diagnostics": diagnostics_sampler.summary(),
                "postgres_activity_diagnostics": postgres_sampler.summary(),
                "commentary_provider_performance": provider_latency_audit(log_dir),
                "database_and_commentary_correctness": correctness,
                "process_log_audit": process_log_audit(log_dir),
                "targets": {
                    "50_concurrent_viewers": args.clients >= 50,
                    "50_viewer_websocket_connections_succeeded": any(
                        item["name"] == "50_viewers" and item["successful_connections"] >= 50 for item in results
                    ),
                    "ball_delivery_p95_under_1_second": all(
                        (item["ball_delivery_latency"]["count"] > 0
                         and item["ball_delivery_latency"]["p95_ms"] is not None
                         and item["ball_delivery_latency"]["p95_ms"] < 1000)
                        for item in results if item["clients"] >= 50
                    ) and any(item["clients"] >= 50 for item in results),
                    "missing_events_after_replay_zero": correctness["overall_replay_complete"],
                    "duplicate_commentary_zero": audit["duplicate_commentary_balls"] == 0,
                    "missing_commentary_zero": audit["missing_commentary_results"] == 0 and commentary_caught_up,
                    "unexpected_http_5xx_zero": unexpected_5xx == 0,
                    "prediction_concurrency_correct": correctness["predictions_all_accepted"] and correctness["duplicate_prediction_rejected"] and audit["duplicate_prediction_groups"] == 0,
                    "chat_rate_limit_correct": correctness.get("chat_rate_limit_pass", False),
                    "authentication_and_admin_authorization_correct": correctness["unauthorized_me_status"] == 401 and correctness["fan_simulator_control_status"] == 403,
                    "regular_50_viewer_connections_stable": any(
                        item["name"] == "50_viewers" and item["unexpected_disconnects"] == 0 for item in results
                    ),
                    "sustained_50_viewer_connections_stable": any(
                        item["name"] == "50_sustained" and item["unexpected_disconnects"] == 0 for item in results
                    ),
                    "commentary_worker_restart_recovered": bool(
                        any(item.get("name") == "commentary_worker_stop_restart" and item.get("commentary_caught_up_after_restart") for item in failure_results)
                    ),
                    "postgres_restart_recovered": (not args.interrupt_postgres) or bool(
                        any(item.get("name") == "isolated_postgresql_interruption" and item.get("commentary_caught_up") for item in failure_results)
                    ),
                },
            }
            report["targets"].update({
                "all_viewers_connected": all(r["viewers_connected"] == r["clients"] for r in results),
                "all_live_balls_within_one_second": all(r["live_deliveries_expected"] > 0 and r["live_deliveries_late_or_missing"] == 0 and (r["ball_delivery_latency"]["max_ms"] or 1000) < 1000 for r in results),
                "ordered_no_duplicates": all(not (r["out_of_order_events"] or r["duplicate_events"]) for r in results),
                "zero_pool_timeouts": all(r["baseline"]["database_pool"]["pool_timeout_count"] == 0 for r in results) and diagnostics_sampler.summary()["max_pool_timeout_count"] == 0,
                "healthy_non_restart_stages": all(not r["viewer_errors"] for r in results if not r["api_restart_injected"]),
                "chat_and_predictions_live": any(r["chat_posts"] and r["prediction_posts"] for r in results),
                "restart_reconnected": correctness["api_restart_reconnects_observed"],
            })
            report["overall_50_viewer_pass"] = all(report["targets"].values())
            output_path.write_text(json.dumps(report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
            return report
    except Exception as exc:
        # Preserve evidence when a scenario exposes a fatal service failure.
        # A failed run must still leave machine-readable results and logs.
        failed_report = {
            "report": "Krikbuzz Live Phase 14 load and reliability benchmark",
            "run_status": "failed",
            "generated_at_utc": datetime.utcnow().isoformat(timespec="seconds") + "Z",
            "failure": {"type": type(exc).__name__, "message": str(exc)},
            "environment": {
                "platform": platform.platform(),
                "architecture": platform.machine(),
                "python": platform.python_version(),
                "logical_cpu_count": os.cpu_count(),
                "database": database_info,
                "api_workers": args.api_workers,
                "database_pool_size": env.get("DATABASE_POOL_SIZE", "5"),
                "database_max_overflow": env.get("DATABASE_MAX_OVERFLOW", "10"),
                "database_pool_timeout_seconds": env.get("DATABASE_POOL_TIMEOUT_SECONDS", "30"),
                "client_count_max": args.clients,
                "scenario_duration_seconds": args.duration_seconds,
                "sustained_duration_seconds": args.sustained_seconds,
                "commentary_provider": env.get("AI_PROVIDER", "none"),
            },
            "completed_scenarios": results,
            "failure_tests": failure_results,
            "rest_latency_by_endpoint": {path: distribution(values) for path, values in metrics.rest_ms.items()},
            "http_status_counts": dict(metrics.statuses),
            "backend_resources": resources.summary(),
            "runtime_diagnostics": diagnostics_sampler.summary(),
            "postgres_activity_diagnostics": postgres_sampler.summary(),
            "process_log_audit": process_log_audit(log_dir),
            "logs_directory": str(log_dir),
            "overall_50_viewer_pass": False,
        }
        output_path.write_text(json.dumps(failed_report, indent=2, sort_keys=True) + "\n", encoding="utf-8")
        raise
    finally:
        diagnostics_sampler.stop.set()
        if diagnostics_task:
            await asyncio.gather(diagnostics_task, return_exceptions=True)
        postgres_sampler.stop.set()
        if postgres_sampler_task:
            await asyncio.gather(postgres_sampler_task, return_exceptions=True)
        postgres_sampler.close()
        if resource_task:
            resources.stop.set()
            await asyncio.gather(resource_task, return_exceptions=True)
        await services.close()


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--clients", type=int, default=50, help="Maximum concurrent viewers (scenarios include 1, 10, 25, and this count).")
    parser.add_argument("--duration-seconds", type=float, default=45, help="Duration for each short concurrency scenario.")
    parser.add_argument("--sustained-seconds", type=float, default=180, help="Duration for the sustained 50-viewer scenario.")
    parser.add_argument("--api-port", type=int, default=8100)
    parser.add_argument("--api-workers", type=int, default=1)
    parser.add_argument("--output", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--pgdata", help="Isolated PostgreSQL PGDATA path, for resource collection and optional interruption.")
    parser.add_argument("--pg-ctl", default="pg_ctl")
    parser.add_argument("--interrupt-postgres", action="store_true", help="Stop the isolated PostgreSQL instance for five seconds and verify recovery.")
    parser.add_argument("--through-25", action="store_true", help="Run only the baseline, 10-viewer and 25-viewer stages before the 50-viewer gate.")
    parser.add_argument("--from-50", action="store_true", help="Run only the regular 50-viewer stage for focused diagnostics.")
    args = parser.parse_args()
    if args.clients < 50:
        parser.error("--clients must be at least 50 for the mandatory 50-viewer scenarios")
    if args.duration_seconds <= 0 or args.sustained_seconds <= 0:
        parser.error("Scenario durations must be positive")
    return args


def main() -> None:
    args = parse_args()
    report = asyncio.run(main_async(args))
    print(json.dumps({"output": str(Path(args.output).resolve()), "overall_50_viewer_pass": report["overall_50_viewer_pass"],
                      "scenarios": len(report["scenarios"]), "targets": report["targets"]}, indent=2))


if __name__ == "__main__":
    main()
