"""Controlled replay of the scheduling dependency at a connection wave boundary."""
import asyncio
import json
import os
import threading
import time
from types import SimpleNamespace
from uuid import uuid4

from fastapi.testclient import TestClient
from sqlalchemy import text

from app.core.config import Settings
from app.core.database import get_db
from app.main import create_app
from sqlalchemy.engine import make_url


def main():
    url = os.environ["KRIKBUZZ_TEST_POSTGRES_URL"]
    parsed = make_url(url)
    if parsed.host != "127.0.0.1" or "phase14" not in (parsed.database or ""):
        raise ValueError("Use a dedicated, migrated local Phase 14 database")
    app = create_app(Settings(database_url=url, database_pool_timeout_seconds=2))
    with TestClient(app) as client:
        name = "probe_" + uuid4().hex[:12]
        login = client.post("/api/auth/signup", json={"email": name + "@example.org", "name": name, "password": "ProbeTestExample001"})
        login.raise_for_status()
        ticket = client.post("/api/auth/ws-ticket", headers={"Authorization": "Bearer " + login.json()["token"]}).json()["ticket"]
        operations = []
        pids = []
        for i in range(15):
            owner = get_db(SimpleNamespace(app=app, url=SimpleNamespace(path="/api/matches/demo/balls")))
            session = next(owner)
            pids.append(session.scalar(text("select pg_backend_pid()")))
            operations.append(owner)
        started = time.monotonic()
        evidence = {"request_id": name, "backend_pids": pids, "threads": threading.active_count()}
        def finish_reads():
            evidence["release_lag_ms"] = round((time.monotonic() - started - .25) * 1000, 2)
            evidence["held_ms"] = round((time.monotonic() - started) * 1000, 2)
            for owner in operations:
                owner.close()
        async def schedule():
            asyncio.get_running_loop().call_later(.25, finish_reads)
        client.portal.call(schedule)
        try:
            with client.websocket_connect("/ws?matchId=demo&since=0", subprotocols=["krikbuzz-live-v1", "krikbuzz-ticket." + ticket]):
                evidence["handshake"] = "accepted"
        except Exception as exc:
            evidence["handshake"] = type(exc).__name__
        client.portal.call(asyncio.sleep, .3)
        print(json.dumps(evidence))


if __name__ == "__main__":
    main()
