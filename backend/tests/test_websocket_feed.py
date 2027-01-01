import asyncio
import hashlib
import threading
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

import pytest
from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient
from sqlalchemy import event, select, update

from app.core.config import Settings
from app.main import create_app
from app.models.base import Base
from app.models.match import Ball
from app.models.user import User, WebSocketTicket
from app.services.websocket import ConnectionManager, OUTBOUND_QUEUE_SIZE, Subscription, replay_events, replay_match_state
from app.services.websocket import publish_ball_notification
from app.services.matches import initialize_demo_match
from app.services.simulator import step_simulator


@pytest.fixture
def match_client() -> Iterator[tuple[TestClient, object]]:
    settings = Settings(
        app_env="test",
        app_name="WebSocket Test API",
        database_url="sqlite+pysqlite:///:memory:",
        api_prefix="/api",
        jwt_secret_key="websocket-test-secret-long-enough-for-hs256-signing",
        jwt_algorithm="HS256",
        access_token_expire_minutes=15,
        admin_email="admin@example.com",
    )
    app = create_app(settings)
    with TestClient(app) as client:
        Base.metadata.create_all(app.state.engine)
        yield client, app


def _init_demo(app):
    with app.state.session_factory() as db:
        match = initialize_demo_match(db)
        return match


def _deliver(app, delivery_factory=None):
    with app.state.session_factory() as db:
        return step_simulator(db, delivery_factory)


def _register_and_ticket(client, app) -> str:
    registered = client.post(
        "/api/auth/register",
        json={"username": "live_fan", "email": "live@example.com", "password": "StrongPass123"},
    )
    assert registered.status_code == 201
    response = client.post(
        "/api/auth/ws-ticket",
        headers={"Authorization": f"Bearer {registered.json()['access_token']}"},
    )
    assert response.status_code == 201
    return response.json()["ticket"]


def _connect(client, url: str, ticket: str | None = None):
    protocols = ["krikbuzz-live-v1"]
    if ticket is not None:
        protocols.append(f"krikbuzz-ticket.{ticket}")
    return client.websocket_connect(url, subprotocols=protocols)


def test_ws_ticket_requires_bearer_and_is_single_use(match_client, caplog) -> None:
    client, app = match_client
    assert client.post("/api/auth/ws-ticket").status_code == 401
    _init_demo(app)
    ticket = _register_and_ticket(client, app)
    assert len(ticket) >= 40
    with app.state.session_factory() as db:
        user = db.scalar(select(User).where(User.email == "live@example.com"))
        assert user is not None
        stored = db.scalar(select(WebSocketTicket).where(WebSocketTicket.user_id == user.id))
        assert stored is not None
        assert stored.token_hash != ticket
        assert stored.token_hash == hashlib.sha256(ticket.encode()).hexdigest()
    with _connect(client, "/ws?matchId=demo&since=0", ticket) as websocket:
        assert websocket is not None
        assert websocket.accepted_subprotocol == "krikbuzz-live-v1"
        assert ticket not in websocket.accepted_subprotocol
    assert ticket not in caplog.text

    with pytest.raises(WebSocketDisconnect) as error:
        with _connect(client, "/ws?matchId=demo&since=0", ticket):
            pass
    assert error.value.code == 4401


def test_ws_rejects_missing_expired_invalid_ticket_and_unknown_match(match_client) -> None:
    client, app = match_client
    _init_demo(app)
    with pytest.raises(WebSocketDisconnect) as no_ticket:
        with _connect(client, "/ws?matchId=demo&since=0"):
            pass
    assert no_ticket.value.code == 4401

    token = _register_and_ticket(client, app)
    with app.state.session_factory() as db:
        user = db.scalar(select(User).where(User.email == "live@example.com"))
        assert user is not None
        # Expired rows cannot be consumed, even when their raw token is known.
        from hashlib import sha256

        db.add(
            WebSocketTicket(
                token_hash=sha256(b"expired-ticket").hexdigest(),
                user_id=user.id,
                expires_at=datetime.now(timezone.utc) - timedelta(seconds=1),
            )
        )
        db.commit()

    for url, ticket_value, expected_code in (
        ("/ws?matchId=demo&since=0", "invalid", 4401),
        ("/ws?matchId=demo&since=0", "expired-ticket", 4401),
        ("/ws?matchId=missing&since=0", token, 4404),
        ("/ws?matchId=demo&since=-1", None, 4400),
    ):
        with pytest.raises(WebSocketDisconnect) as error:
            with _connect(client, url, ticket_value):
                pass
        assert error.value.code == expected_code


def test_ws_replays_ascending_persisted_events_with_gaps(match_client) -> None:
    client, app = match_client
    match = _init_demo(app)
    for runs in (1, 2, 4):
        _deliver(app, lambda _state, value=runs: {"batter_runs": value})
    with app.state.session_factory() as db:
        db.execute(update(Ball).where(Ball.match_id == match.id, Ball.seq == 2).values(seq=9))
        db.commit()

    ticket = _register_and_ticket(client, app)
    with _connect(client, f"/ws?matchId={match.id}&since=1", ticket) as websocket:
        events = [websocket.receive_json() for _ in range(2)]
    assert [event["seq"] for event in events] == [3, 9]
    assert [event["type"] for event in events] == ["ball", "ball"]
    assert events[0]["match_id"] == str(match.id)
    assert events[0]["total_score"] == 5
    assert events[0]["overs"] == "0.2"
    assert events[0]["legal_delivery"] is True
    assert "timestamp" in events[0]


def test_original_ws_url_contract_delivers_ball_events_with_increasing_integer_sequences(match_client) -> None:
    client, app = match_client
    _init_demo(app)
    _deliver(app, lambda _state: {"batter_runs": 2})
    _deliver(app, lambda _state: {"batter_runs": 4})
    ticket = _register_and_ticket(client, app)
    with _connect(client, "/ws?matchId=demo&since=0", ticket) as websocket:
        events = [websocket.receive_json(), websocket.receive_json()]
    assert [event["type"] for event in events] == ["ball", "ball"]
    assert [event["seq"] for event in events] == [1, 2]
    assert all(isinstance(event["seq"], int) for event in events)


def test_empty_replay_and_unknown_match_are_handled(match_client) -> None:
    client, app = match_client
    _init_demo(app)
    ticket = _register_and_ticket(client, app)
    with _connect(client, "/ws?matchId=demo&since=0", ticket) as websocket:
        assert websocket is not None


def test_websocket_disconnect_returns_database_session_and_cleans_subscription(match_client) -> None:
    client, app = match_client
    _init_demo(app)
    ticket = _register_and_ticket(client, app)
    active_dbapi_connections = 0

    def on_checkout(*_args):
        nonlocal active_dbapi_connections
        active_dbapi_connections += 1

    def on_checkin(*_args):
        nonlocal active_dbapi_connections
        active_dbapi_connections -= 1

    event.listen(app.state.engine, "checkout", on_checkout)
    event.listen(app.state.engine, "checkin", on_checkin)
    with _connect(client, "/ws?matchId=demo&since=0", ticket):
        assert app.state.websocket_manager.active_connections == 1
    assert app.state.websocket_manager.active_connections == 0
    assert active_dbapi_connections == 0


def test_websocket_exception_cleans_subscription_and_database_session(match_client, monkeypatch) -> None:
    client, app = match_client
    _init_demo(app)
    ticket = _register_and_ticket(client, app)
    active_dbapi_connections = 0

    def on_checkout(*_args):
        nonlocal active_dbapi_connections
        active_dbapi_connections += 1

    def on_checkin(*_args):
        nonlocal active_dbapi_connections
        active_dbapi_connections -= 1

    event.listen(app.state.engine, "checkout", on_checkout)
    event.listen(app.state.engine, "checkin", on_checkin)

    replay_started = threading.Event()

    def fail_replay(*_args, **_kwargs):
        replay_started.set()
        raise RuntimeError("injected replay error")

    monkeypatch.setattr("app.main.replay_events", fail_replay)
    with pytest.raises(RuntimeError, match="injected replay error"):
        with _connect(client, "/ws?matchId=demo&since=0", ticket):
            assert replay_started.wait(5)
    assert app.state.websocket_manager.active_connections == 0
    assert active_dbapi_connections == 0


def test_ws_replays_from_zero_and_logout_revokes_unconsumed_tickets(match_client) -> None:
    client, app = match_client
    _init_demo(app)
    _deliver(app, lambda _state: {"batter_runs": 6})
    registered = client.post(
        "/api/auth/register",
        json={"username": "logout_fan", "email": "logout@example.com", "password": "StrongPass123"},
    )
    token = registered.json()["access_token"]
    response = client.post("/api/auth/ws-ticket", headers={"Authorization": f"Bearer {token}"})
    ticket = response.json()["ticket"]
    with _connect(client, "/ws?matchId=demo&since=0", ticket) as websocket:
        event = websocket.receive_json()
    assert event["seq"] == 1
    assert event["total_runs"] == 6

    response = client.post("/api/auth/ws-ticket", headers={"Authorization": f"Bearer {token}"})
    unconsumed = response.json()["ticket"]
    assert client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    with pytest.raises(WebSocketDisconnect) as error:
        with _connect(client, "/ws?matchId=demo&since=1", unconsumed):
            pass
    assert error.value.code == 4401


def test_logout_closes_only_that_users_active_websockets(match_client) -> None:
    client, app = match_client
    _init_demo(app)

    def create_user(username: str, email: str):
        registered = client.post(
            "/api/auth/register",
            json={"username": username, "email": email, "password": "StrongPass123"},
        )
        token = registered.json()["access_token"]
        ticket_response = client.post(
            "/api/auth/ws-ticket", headers={"Authorization": f"Bearer {token}"}
        )
        return registered.json()["user"]["id"], token, ticket_response.json()["ticket"]

    first_id_raw, first_token, first_ticket = create_user("socket_one", "one@example.com")
    second_id_raw, _, second_ticket = create_user("socket_two", "two@example.com")
    first_id = UUID(first_id_raw)
    second_id = UUID(second_id_raw)
    manager = app.state.websocket_manager

    with _connect(client, "/ws?matchId=demo&since=0", first_ticket) as first_socket:
        with _connect(client, "/ws?matchId=demo&since=0", second_ticket) as second_socket:
            assert first_socket.accepted_subprotocol == "krikbuzz-live-v1"
            assert second_socket.accepted_subprotocol == "krikbuzz-live-v1"
            assert len(manager.subscriptions_by_user[first_id]) == 1
            assert len(manager.subscriptions_by_user[second_id]) == 1
            assert first_socket.receive_json()["type"] == "match.state"
            assert second_socket.receive_json()["type"] == "match.state"

            response = client.post(
                "/api/auth/logout", headers={"Authorization": f"Bearer {first_token}"}
            )
            assert response.status_code == 200
            with pytest.raises(WebSocketDisconnect) as closed:
                first_socket.receive_json()
            assert closed.value.code == 4401
            assert first_id not in manager.subscriptions_by_user
            assert len(manager.subscriptions_by_user[second_id]) == 1

    assert second_id not in manager.subscriptions_by_user


def test_manager_catches_up_multiple_clients_and_isolates_matches(match_client) -> None:
    _, app = match_client
    first = _init_demo(app)
    _deliver(app, lambda _state: {"batter_runs": 4})
    class FakeWebSocket:
        async def close(self, **_kwargs):
            return None

    manager = ConnectionManager(app.state.session_factory)
    a = Subscription(FakeWebSocket(), first.id, 0)
    b = Subscription(FakeWebSocket(), first.id, 0)
    other = Subscription(FakeWebSocket(), uuid4(), 1)

    async def check() -> None:
        await manager.register(a)
        await manager.register(b)
        await manager.register(other)
        await manager.publish_hint(first.id)
        await manager.publish_hint(first.id)  # duplicate notification hint
        assert (await a.queue.get())["seq"] == 1
        assert (await b.queue.get())["seq"] == 1
        assert other.queue.empty()

    asyncio.run(check())


def test_manager_coalesces_replay_work_for_all_clients(match_client) -> None:
    _, app = match_client
    match = _init_demo(app)
    _deliver(app, lambda _state: {"batter_runs": 4})

    class FakeWebSocket:
        async def close(self, **_kwargs):
            return None

    manager = ConnectionManager(app.state.session_factory)
    subscriptions = [Subscription(FakeWebSocket(), match.id, 0) for _ in range(25)]
    state = replay_match_state(app.state.session_factory, match.id)

    async def check() -> None:
        for sub in subscriptions:
            manager.prime_match_state(sub, state)
            await manager.register(sub)
        for _ in range(25):
            manager.schedule_match_drain(match.id)
        task = manager._match_tasks[match.id]
        await task
        await asyncio.sleep(0)
        assert manager.catch_up_runs == 1
        assert manager.catch_up_queries == 4
        assert all(sub.queue.qsize() == 1 for sub in subscriptions)
        await manager.shutdown()
        assert manager.active_background_tasks == 0

    asyncio.run(check())


def test_websocket_lifecycle_snapshot_recovers_innings_transition_once(match_client, monkeypatch) -> None:
    _, app = match_client
    match = _init_demo(app)
    import app.services.matches as match_service

    monkeypatch.setattr(match_service, "DEMO_OVERS_LIMIT", 1)
    for _ in range(6):
        _deliver(app, lambda _state: {"batter_runs": 0})
    state = replay_match_state(app.state.session_factory, match.id)

    class FakeWebSocket:
        async def close(self, **_kwargs):
            return None

    manager = ConnectionManager(app.state.session_factory)
    sub = Subscription(FakeWebSocket(), match.id, 6)
    manager.prime_match_state(sub, state)

    async def check() -> None:
        await manager.register(sub)
        # The simulator commits the innings transition before the state query.
        _deliver(app, lambda _state: {"batter_runs": 0})
        await manager.publish_hint(match.id)
        events = [sub.queue.get_nowait() for _ in range(sub.queue.qsize())]
        state_events = [event for event in events if event.get("type") == "match.state"]
        assert len(state_events) == 1
        assert state_events[0]["cycle"]["cycle_number"] == 1
        assert state_events[0]["current_innings"]["innings_number"] == 2
        assert state_events[0]["current_innings"]["target"] == 1
        await manager.publish_hint(match.id)
        assert sub.queue.empty()
        await manager.shutdown()

    asyncio.run(check())


def test_manager_shutdown_cancels_and_awaits_owned_background_tasks(match_client) -> None:
    _, app = match_client
    manager = ConnectionManager(app.state.session_factory)

    async def check() -> None:
        task = asyncio.create_task(asyncio.sleep(30))
        manager._track_task(task)
        await manager.shutdown()
        assert task.done() and task.cancelled()
        assert manager.active_background_tasks == 0

    asyncio.run(check())


def test_replay_live_handoff_keeps_events_committed_during_snapshot(match_client, monkeypatch) -> None:
    _, app = match_client
    match = _init_demo(app)
    _deliver(app, lambda _state: {"batter_runs": 1})

    class FakeWebSocket:
        async def close(self, **_kwargs):
            return None

    manager = ConnectionManager(app.state.session_factory)
    sub = Subscription(FakeWebSocket(), match.id, 0)
    manager.prime_match_state(sub, replay_match_state(app.state.session_factory, match.id))
    query_started = threading.Event()
    allow_query = threading.Event()

    from app.services import websocket as websocket_service

    replay_match_events = websocket_service.replay_match_events

    def delayed_replay(*args, **kwargs):
        query_started.set()
        assert allow_query.wait(5)
        return replay_match_events(*args, **kwargs)

    monkeypatch.setattr(websocket_service, "replay_match_events", delayed_replay)

    async def check() -> None:
        await sub.dispatch_lock.acquire()
        await manager.register(sub)
        pending_notification = asyncio.create_task(manager.publish_hint(match.id))
        assert await asyncio.to_thread(query_started.wait, 5)
        _deliver(app, lambda _state: {"batter_runs": 4})
        history = replay_events(app.state.session_factory, match.id, 0)
        sub.last_enqueued = int(history[-1]["seq"])
        sub.dispatch_lock.release()
        allow_query.set()
        await pending_notification
        assert [event["seq"] for event in history] == [1, 2]
        assert sub.queue.empty()

    asyncio.run(check())


def test_queue_overflow_marks_client_for_reconnect(match_client) -> None:
    _, app = match_client
    match = _init_demo(app)
    for _ in range(OUTBOUND_QUEUE_SIZE + 1):
        _deliver(app, lambda _state: {"batter_runs": 0})

    class FakeWebSocket:
        def __init__(self):
            self.close_code = None

        async def close(self, *, code: int, reason: str):
            self.close_code = code

    ws = FakeWebSocket()
    sub = Subscription(ws, match.id, 0)
    healthy_ws = FakeWebSocket()
    healthy = Subscription(healthy_ws, match.id, OUTBOUND_QUEUE_SIZE)
    manager = ConnectionManager(app.state.session_factory)
    manager.prime_match_state(sub, replay_match_state(app.state.session_factory, match.id))
    manager.prime_match_state(healthy, replay_match_state(app.state.session_factory, match.id))
    for seq in range(OUTBOUND_QUEUE_SIZE):
        sub.queue.put_nowait({"seq": seq})

    async def check() -> None:
        await manager.register(sub)
        await manager.register(healthy)
        await manager.publish_hint(match.id)
        await asyncio.sleep(0)
        assert sub.closed is True
        assert ws.close_code == 1013
        assert healthy.queue.qsize() == 1
        assert healthy.queue.get_nowait()["seq"] == OUTBOUND_QUEUE_SIZE + 1
        assert healthy_ws.close_code is None

    asyncio.run(check())


def test_logout_before_connection_registration_is_rechecked(match_client, monkeypatch) -> None:
    client, app = match_client
    _init_demo(app)
    registered = client.post(
        "/api/auth/register",
        json={"username": "race_fan", "email": "race@example.com", "password": "StrongPass123"},
    )
    token = registered.json()["access_token"]
    user_id = UUID(registered.json()["user"]["id"])
    ticket = client.post(
        "/api/auth/ws-ticket", headers={"Authorization": f"Bearer {token}"}
    ).json()["ticket"]
    manager = app.state.websocket_manager
    original_register = manager.register

    async def register_after_logout(sub, **kwargs):
        # Simulate logout committing and disconnecting just before the socket
        # is inserted into the local manager's registry.
        with app.state.session_factory() as db:
            db.execute(update(User).where(User.id == user_id).values(token_version=User.token_version + 1))
            db.commit()
        await manager.disconnect_user(user_id)
        return await original_register(sub, **kwargs)

    monkeypatch.setattr(manager, "register", register_after_logout)
    with _connect(client, "/ws?matchId=demo&since=0", ticket) as websocket:
        with pytest.raises(WebSocketDisconnect) as error:
            websocket.receive_json()
    assert error.value.code == 4401
    assert user_id not in manager.subscriptions_by_user


def test_notification_failure_does_not_affect_committed_ball(match_client) -> None:
    _, app = match_client
    match = _init_demo(app)
    ball = _deliver(app, lambda _state: {"batter_runs": 4})
    assert ball is not None

    class FailingEngine:
        class dialect:
            name = "postgresql"

        def begin(self):
            raise RuntimeError("notification connection unavailable")

    publish_ball_notification(FailingEngine(), match.id, ball.seq)
    with app.state.session_factory() as db:
        assert db.scalar(select(Ball).where(Ball.match_id == match.id, Ball.seq == ball.seq)) is not None


def test_manager_shutdown_closes_and_removes_active_connections(match_client) -> None:
    _, app = match_client

    class FakeWebSocket:
        def __init__(self):
            self.close_code = None

        async def close(self, *, code: int, reason: str):
            self.close_code = code

    user_id = uuid4()
    match_id = uuid4()
    websocket = FakeWebSocket()
    sub = Subscription(websocket, match_id, 0, user_id=user_id)
    manager = ConnectionManager(app.state.session_factory)

    async def check() -> None:
        await manager.register(sub)
        await manager.shutdown()

    asyncio.run(check())
    assert websocket.close_code == 1001
    assert manager.subscriptions == {}
    assert manager.subscriptions_by_user == {}

