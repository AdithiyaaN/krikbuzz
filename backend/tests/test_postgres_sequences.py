"""Opt-in PostgreSQL tests; set KRIKBUZZ_TEST_POSTGRES_URL to a test database.

Each test owns a temporary schema and drops it afterward. The configured
application DATABASE_URL is deliberately not used implicitly.
"""
import os
import asyncio
import json
import threading
from datetime import datetime, timedelta, timezone
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import psycopg
import pytest
from sqlalchemy import create_engine, select, text
from sqlalchemy.engine import make_url

from app.models.base import Base
from app.models.match import Ball, Match
from app.models.chat import ChatMessage
from app.models.ai import Commentary
from app.core.config import Settings
from app.core.database import create_database_engine
from app.models.prediction import Prediction
from app.models.user import User
from app.predictions import PredictionBucket
from app.services.matches import allocate_ball_sequence, initialize_demo_match
from app.services.predictions import DuplicatePrediction, settle_over_market, submit_prediction
from app.services.websocket import (
    NOTIFY_CHANNEL,
    ConnectionManager,
    NotificationListener,
    Subscription,
    consume_ticket,
    issue_ticket,
    publish_ball_notification,
)
from app.services.simulator import step_simulator
from app.services.simulator import prepare_demo_state
from app.services.chat import ChatRateLimited, create_message
from app.services.commentary import claim_commentary_job, process_one_commentary_job, scan_for_commentary_jobs
from app.services.ask_match import AskRateLimited, consume_ask_rate_limit
from app.simulator import SIMULATOR_LOCK_KEY, _try_acquire_controller_lock, simulator_controller_active

POSTGRES_TEST_URL = os.getenv("KRIKBUZZ_TEST_POSTGRES_URL")
pytestmark = pytest.mark.skipif(not POSTGRES_TEST_URL, reason="KRIKBUZZ_TEST_POSTGRES_URL is not set")


@pytest.fixture
def postgres_session_factory() -> Iterator[tuple[object, object, Match]]:
    assert POSTGRES_TEST_URL
    schema = f"krikbuzz_test_{uuid4().hex}"
    admin_engine = create_engine(POSTGRES_TEST_URL, pool_pre_ping=True)
    with admin_engine.begin() as connection:
        connection.execute(text(f'CREATE SCHEMA "{schema}"'))

    scoped_url = make_url(POSTGRES_TEST_URL).update_query_dict({"options": f"-csearch_path={schema}"})
    engine = create_engine(scoped_url, pool_size=5, max_overflow=10, pool_pre_ping=True)
    try:
        Base.metadata.create_all(engine)
        from sqlalchemy.orm import sessionmaker

        session_factory = sessionmaker(bind=engine, expire_on_commit=False)
        with session_factory() as db:
            match = initialize_demo_match(db)
            match_id = match.id
        with session_factory() as db:
            match = db.get(Match, match_id)
            assert match is not None
        yield engine, session_factory, match
    finally:
        engine.dispose()
        with admin_engine.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin_engine.dispose()


def test_postgres_sequence_allocations_are_unique_under_concurrency(postgres_session_factory) -> None:
    _, session_factory, match = postgres_session_factory

    def allocate() -> int:
        with session_factory() as db:
            with db.begin():
                return allocate_ball_sequence(db, match.id)

    with ThreadPoolExecutor(max_workers=8) as executor:
        allocated = list(executor.map(lambda _item: allocate(), range(24)))
    assert len(set(allocated)) == 24
    assert sorted(allocated) == list(range(1, 25))


def test_postgres_sequence_is_not_reused_after_transaction_rollback(postgres_session_factory) -> None:
    _, session_factory, match = postgres_session_factory
    allocated_before_rollback: int | None = None
    with session_factory() as db:
        try:
            with db.begin():
                allocated_before_rollback = allocate_ball_sequence(db, match.id)
                raise RuntimeError("force transaction rollback")
        except RuntimeError:
            pass

    with session_factory() as db:
        with db.begin():
            allocated_after_rollback = allocate_ball_sequence(db, match.id)
    assert allocated_before_rollback is not None
    assert allocated_after_rollback > allocated_before_rollback


def test_postgres_chat_sequence_and_rate_limit_are_safe_under_concurrency(postgres_session_factory) -> None:
    _, session_factory, match = postgres_session_factory
    with session_factory() as db:
        user = User(username="chat_racer", email="chat-racer@example.com", hashed_password="not-used")
        db.add(user)
        db.commit()
        user_id = user.id

    def submit(index: int) -> int | None:
        with session_factory() as db:
            user = db.get(User, user_id)
            assert user is not None
            try:
                return create_message(
                    db, match_id=match.id, user=user, content=f"Concurrent cricket message {index}",
                    moderation_reason="approved",
                ).chat_seq
            except ChatRateLimited:
                return None

    with ThreadPoolExecutor(max_workers=8) as executor:
        results = list(executor.map(submit, range(8)))
    accepted = sorted(seq for seq in results if seq is not None)
    assert len(accepted) == 5
    assert len(set(accepted)) == 5
    with session_factory() as db:
        persisted = db.scalars(
            select(ChatMessage).where(ChatMessage.match_id == match.id).order_by(ChatMessage.chat_seq)
        ).all()
        assert [message.chat_seq for message in persisted] == accepted
        assert len(persisted) == 5


def test_postgres_chat_sequence_gaps_are_allowed_after_rollback(postgres_session_factory) -> None:
    _, session_factory, match = postgres_session_factory
    with session_factory() as db:
        user = User(username="chat_rollback", email="chat-rollback@example.com", hashed_password="not-used")
        db.add(user)
        db.commit()
        user_id = user.id
    with session_factory() as db:
        user = db.get(User, user_id)
        assert user is not None
        db.rollback()
        try:
            with db.begin():
                from app.services.chat import _allocate_chat_seq
                _allocate_chat_seq(db, match.id)
                raise RuntimeError("force rollback")
        except RuntimeError:
            db.rollback()
    with session_factory() as db:
        user = db.get(User, user_id)
        assert user is not None
        message = create_message(
            db, match_id=match.id, user=user, content="Committed after rollback", moderation_reason="approved"
        )
        assert message.chat_seq > 1


def test_postgres_commentary_jobs_claim_once_and_recover_expired_worker(postgres_session_factory) -> None:
    _, session_factory, match = postgres_session_factory
    with session_factory() as db:
        ball = step_simulator(db, lambda _state: {"batter_runs": 4})
        assert ball is not None
    settings = Settings(
        database_url=POSTGRES_TEST_URL,
        jwt_secret_key="ai-integration-test-secret-at-least-32-characters",
        admin_email="ai-test@example.com",
        ai_provider="none",
    )
    assert scan_for_commentary_jobs(session_factory, settings) == 1
    with ThreadPoolExecutor(max_workers=2) as executor:
        claims = list(executor.map(
            lambda worker: claim_commentary_job(session_factory, worker_id=worker, lease_seconds=5),
            ("worker-a", "worker-b"),
        ))
    claimed = [job_id for job_id in claims if job_id is not None]
    assert len(claimed) == 1
    with session_factory() as db:
        job = db.get(Commentary, claimed[0])
        assert job is not None and job.generation_status == "processing"
        job.locked_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        db.commit()
    recovered = claim_commentary_job(session_factory, worker_id="worker-restarted", lease_seconds=5)
    assert recovered == claimed[0]
    with session_factory() as db:
        job = db.get(Commentary, recovered)
        assert job is not None
        assert job.generation_status == "processing"
        assert job.attempt_count == 2
        assert job.locked_by == "worker-restarted"


def test_postgres_commentary_persists_monotonic_independent_sequence(postgres_session_factory) -> None:
    engine, session_factory, match = postgres_session_factory
    settings = Settings(
        database_url=POSTGRES_TEST_URL,
        jwt_secret_key="ai-integration-test-secret-at-least-32-characters",
        admin_email="ai-test@example.com",
        ai_provider="none",
    )
    with session_factory() as db:
        first_ball = step_simulator(db, lambda _state: {"batter_runs": 4})
        assert first_ball is not None
    scan_for_commentary_jobs(session_factory, settings)
    assert asyncio.run(process_one_commentary_job(session_factory, None, settings, worker_id="ai-seq-worker"))
    with session_factory() as db:
        first = db.scalar(select(Commentary).where(Commentary.ball_id == first_ball.id))
        assert first is not None and first.commentary_seq == 1
        allocate_ball_sequence(db, match.id)
        db.commit()
        next_ball = step_simulator(db, lambda _state: {"batter_runs": 6})
        assert next_ball is not None
    scan_for_commentary_jobs(session_factory, settings)
    assert asyncio.run(process_one_commentary_job(session_factory, None, settings, worker_id="ai-seq-worker"))
    with session_factory() as db:
        second = db.scalar(select(Commentary).where(Commentary.ball_id == next_ball.id))
        assert second is not None and second.commentary_seq == 2
        assert next_ball.seq == 3
        assert second.commentary_seq != next_ball.seq


def test_postgres_concurrent_commentary_workers_create_one_result_per_ball(postgres_session_factory) -> None:
    _, session_factory, _match = postgres_session_factory
    settings = Settings(
        database_url=POSTGRES_TEST_URL,
        jwt_secret_key="ai-concurrent-worker-test-secret-at-least-32-chars",
        admin_email="ai-worker-test@example.com",
        ai_provider="none",
    )
    with session_factory() as db:
        ball = step_simulator(db, lambda _state: {"batter_runs": 1})
        assert ball is not None
    assert scan_for_commentary_jobs(session_factory, settings) == 1

    def process(worker_id: str) -> bool:
        return asyncio.run(process_one_commentary_job(session_factory, None, settings, worker_id=worker_id))

    with ThreadPoolExecutor(max_workers=2) as executor:
        list(executor.map(process, ("worker-race-a", "worker-race-b")))
    with session_factory() as db:
        rows = db.scalars(select(Commentary).where(Commentary.ball_id == ball.id)).all()
        assert len(rows) == 1
        assert rows[0].generation_status == "completed"
        assert rows[0].commentary_seq == 1


def test_postgres_ask_rate_limit_is_atomic_across_concurrent_requests(postgres_session_factory) -> None:
    _, session_factory, _ = postgres_session_factory
    with session_factory() as db:
        user = User(username="ask_racer", email="ask-racer@example.com", hashed_password="not-used")
        db.add(user)
        db.commit()
        user_id = user.id

    def request() -> bool:
        with session_factory() as db:
            try:
                consume_ask_rate_limit(db, user_id, limit=3, window_seconds=60)
                return True
            except AskRateLimited:
                return False

    with ThreadPoolExecutor(max_workers=8) as executor:
        allowed = list(executor.map(lambda _index: request(), range(8)))
    assert allowed.count(True) == 3
    assert allowed.count(False) == 5


def test_postgres_advisory_lock_allows_only_one_simulator_controller(postgres_session_factory) -> None:
    engine, _, _ = postgres_session_factory
    first = _try_acquire_controller_lock(engine)
    assert first is not None
    try:
        assert simulator_controller_active(engine) is True
        assert _try_acquire_controller_lock(engine) is None
    finally:
        first.scalar(
            text("SELECT pg_advisory_unlock(hashtextextended(:lock_key, 0))"),
            {"lock_key": SIMULATOR_LOCK_KEY},
        )
        first.close()

    next_controller = _try_acquire_controller_lock(engine)
    assert next_controller is not None
    next_controller.scalar(
        text("SELECT pg_advisory_unlock(hashtextextended(:lock_key, 0))"),
        {"lock_key": SIMULATOR_LOCK_KEY},
    )
    next_controller.close()
    assert simulator_controller_active(engine) is False


def test_postgres_websocket_ticket_is_single_use_under_concurrency(postgres_session_factory) -> None:
    _, session_factory, _ = postgres_session_factory
    with session_factory() as db:
        user = User(
            username="ticket_race",
            email="ticket-race@example.com",
            hashed_password="test-hash",
            role="user",
            is_active=True,
        )
        db.add(user)
        db.commit()
        user_id = user.id
        ticket = issue_ticket(db, user)["ticket"]

    barrier = threading.Barrier(2)

    def consume() -> bool:
        barrier.wait()
        with session_factory() as db:
            return consume_ticket(db, str(ticket)) is not None

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(lambda _item: consume(), range(2)))
    assert outcomes.count(True) == 1
    assert outcomes.count(False) == 1
    with session_factory() as db:
        user = db.get(User, user_id)
        assert user is not None


def test_postgres_duplicate_prediction_is_serialized_by_market_lock(postgres_session_factory) -> None:
    _, session_factory, match = postgres_session_factory
    with session_factory() as db:
        prepare_demo_state(db)
    with session_factory() as db:
        user = User(
            username="prediction_race",
            email="prediction-race@example.com",
            hashed_password="test-hash",
            role="user",
            is_active=True,
        )
        db.add(user)
        db.commit()
        user_id = user.id
        innings_id = db.get(Match, match.id).current_innings_id
    assert innings_id is not None

    barrier = threading.Barrier(2)

    def submit() -> bool:
        barrier.wait()
        with session_factory() as db:
            current_user = db.get(User, user_id)
            current_match = db.get(Match, match.id)
            assert current_user is not None and current_match is not None
            try:
                submit_prediction(
                    db,
                    match=current_match,
                    user=current_user,
                    innings_id=innings_id,
                    over_number=1,
                    bucket=PredictionBucket.ZERO_TO_FIVE,
                )
                return True
            except DuplicatePrediction:
                return False

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(lambda _item: submit(), range(2)))
    assert outcomes.count(True) == 1
    assert outcomes.count(False) == 1


def test_postgres_concurrent_settlement_is_idempotent(postgres_session_factory) -> None:
    _, session_factory, match = postgres_session_factory
    with session_factory() as db:
        prepare_demo_state(db)
    with session_factory() as db:
        user = User(
            username="settlement_race",
            email="settlement-race@example.com",
            hashed_password="test-hash",
            role="user",
            is_active=True,
        )
        db.add(user)
        db.commit()
        user_id = user.id
        innings_id = db.get(Match, match.id).current_innings_id
    assert innings_id is not None
    with session_factory() as db:
        current_match = db.get(Match, match.id)
        current_user = db.get(User, user_id)
        assert current_match is not None and current_user is not None
        submit_prediction(
            db,
            match=current_match,
            user=current_user,
            innings_id=innings_id,
            over_number=1,
            bucket=PredictionBucket.ZERO_TO_FIVE,
        )
    with session_factory() as db:
        ball = step_simulator(db, lambda _state: {"batter_runs": 4})
    assert ball is not None

    barrier = threading.Barrier(2)

    def settle() -> tuple[str, int]:
        barrier.wait()
        with session_factory() as db:
            with db.begin():
                market = settle_over_market(db, match.id, innings_id, 1)
                return market.status, market.actual_runs

    with ThreadPoolExecutor(max_workers=2) as executor:
        outcomes = list(executor.map(lambda _item: settle(), range(2)))
    assert outcomes == [("settled", 4), ("settled", 4)]
    with session_factory() as db:
        prediction = db.scalar(select(Prediction).where(Prediction.user_id == user_id))
        assert prediction is not None
        assert prediction.awarded_points == 10
        assert prediction.settlement_status == "settled"


def test_postgres_notification_is_post_commit_and_reaches_multiple_listeners(postgres_session_factory) -> None:
    engine, session_factory, match = postgres_session_factory
    raw_url = make_url(POSTGRES_TEST_URL).set(drivername="postgresql").render_as_string(hide_password=False)
    listeners = [psycopg.connect(raw_url, autocommit=True) for _ in range(2)]
    try:
        for listener in listeners:
            listener.execute(f"LISTEN {NOTIFY_CHANNEL}")
        with session_factory() as db:
            ball = step_simulator(db, lambda _state: {"batter_runs": 3})
        assert ball is not None
        # step_simulator's transaction has exited before this separate NOTIFY transaction.
        publish_ball_notification(engine, match.id, ball.seq)
        observed = []
        for listener in listeners:
            notification = next(iter(listener.notifies(timeout=5.0)))
            payload = json.loads(notification.payload)
            assert payload == {"match_id": str(match.id), "seq": ball.seq}
            with session_factory() as db:
                persisted = db.scalar(
                    select(Ball).where(
                        Ball.match_id == match.id,
                        Ball.seq == ball.seq,
                    )
                )
                assert persisted is not None
            observed.append(payload["seq"])
        assert observed == [ball.seq, ball.seq]
    finally:
        for listener in listeners:
            listener.close()


def test_postgres_listener_reconnect_recovers_missed_committed_event(postgres_session_factory) -> None:
    engine, session_factory, match = postgres_session_factory

    class FakeWebSocket:
        async def close(self, **_kwargs):
            return None

    with session_factory() as db:
        first_ball = step_simulator(db, lambda _state: {"batter_runs": 1})
    assert first_ball is not None
    manager = ConnectionManager(session_factory)
    sub = Subscription(FakeWebSocket(), match.id, first_ball.seq)

    async def exercise_reconnect() -> None:
        await manager.register(sub)
        listener = NotificationListener(engine, manager)
        listener.start()
        try:
            deadline = asyncio.get_running_loop().time() + 10
            while listener.backend_pid is None and asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(0.05)
            old_pid = listener.backend_pid
            assert old_pid is not None
            with engine.begin() as connection:
                assert connection.scalar(
                    text("SELECT pg_terminate_backend(:pid)"), {"pid": old_pid}
                ) is True
            with session_factory() as db:
                missed_ball = step_simulator(db, lambda _state: {"batter_runs": 4})
            assert missed_ball is not None
            # The notification is intentionally issued while the listener is down.
            publish_ball_notification(engine, match.id, missed_ball.seq)
            replayed = await asyncio.wait_for(sub.queue.get(), timeout=12)
            assert replayed["seq"] == missed_ball.seq
            assert replayed["total_runs"] == 4
            assert listener.backend_pid is not None
            assert listener.backend_pid != old_pid
        finally:
            listener.stop()
            await manager.unregister(sub)

    asyncio.run(exercise_reconnect())


def test_postgres_listener_stays_connected_across_idle_notification_timeouts(postgres_session_factory) -> None:
    engine, session_factory, _match = postgres_session_factory
    manager = ConnectionManager(session_factory)

    async def exercise_idle_listener() -> None:
        listener = NotificationListener(engine, manager)
        listener.start()
        try:
            deadline = asyncio.get_running_loop().time() + 10
            while listener.backend_pid is None and asyncio.get_running_loop().time() < deadline:
                await asyncio.sleep(0.05)
            initial_pid = listener.backend_pid
            assert initial_pid is not None
            await asyncio.sleep(2.3)
            assert listener.backend_pid == initial_pid
            assert listener.reconnect_count == 0
            assert manager.catch_up_runs == 0
        finally:
            listener.stop()
            await manager.shutdown()

    asyncio.run(exercise_idle_listener())


def test_postgres_pool_diagnostics_track_checked_out_and_returned_connections() -> None:
    assert POSTGRES_TEST_URL
    settings = Settings(
        app_env="test",
        app_name="Pool diagnostics test",
        database_url=POSTGRES_TEST_URL,
        jwt_secret_key="pool-diagnostics-secret-long-enough-for-tests",
        admin_email="pool-diagnostics@example.com",
    )
    engine = create_database_engine(settings)
    diagnostics = engine._krikbuzz_pool_diagnostics
    try:
        with engine.connect() as connection:
            connection.execute(text("SELECT 1"))
            active = diagnostics.snapshot()
            assert active["checked_out"] == 1
            assert active["configured_max_connections"] == 15
            assert active["checkout_wait_count"] >= 1
            assert active["oldest_active_checkouts"][0]["checkout_origin"]
        idle = diagnostics.snapshot()
        assert idle["checked_out"] == 0
        assert idle["checkin_count"] >= 1
        assert idle["max_connection_hold_ms"] is not None
        assert idle["max_checkout_wait_ms"] is not None
    finally:
        engine.dispose()


def test_bounded_database_execution_releases_connections_across_waves(postgres_session_factory):
    from app.core.execution import DatabaseExecution

    engine, factory, match = postgres_session_factory

    async def exercise():
        execution = DatabaseExecution(factory, limit=3, wait_seconds=2)
        user_id = uuid4()
        with factory.begin() as db:
            db.add(User(id=user_id, username="wave", email="wave@example.org", hashed_password="test"))

        def issue(db):
            return issue_ticket(db, db.get(User, user_id))["ticket"]

        def consume(db, ticket):
            user = consume_ticket(db, ticket)
            return user.id if user else None

        # Each wave exceeds both execution slots and the test engine's pool.
        for _ in range(3):
            tickets = await asyncio.gather(*(execution.session(issue) for _ in range(24)))
            assert len(set(tickets)) == 24
            ids = await asyncio.gather(*(execution.session(lambda db, t=t: consume(db, t)) for t in tickets))
            assert ids == [user_id] * 24
            assert await execution.session(lambda db: consume(db, tickets[0])) is None
            assert await execution.session(lambda db: db.get(Match, match.id).slug) == "demo"
            assert engine.pool.checkedout() == 0
            assert not execution.active

    asyncio.run(exercise())


def test_cancelled_database_operation_holds_slot_until_rollback(postgres_session_factory):
    from app.core.execution import DatabaseBusy, DatabaseExecution

    engine, factory, match = postgres_session_factory
    started = threading.Event()
    finish = threading.Event()

    def interrupted_write(db):
        db.execute(text("UPDATE matches SET slug='uncommitted' WHERE id=:id"), {"id": match.id})
        started.set()
        if not finish.wait(5):
            raise AssertionError("The event loop did not resume")
        raise ValueError("rollback this unit of work")

    async def exercise():
        execution = DatabaseExecution(factory, limit=1, wait_seconds=.1)
        task = asyncio.create_task(execution.session(interrupted_write))
        try:
            assert await asyncio.to_thread(started.wait, 3)
            task.cancel()
            with pytest.raises(DatabaseBusy):
                await execution.session(lambda db: db.scalar(text("SELECT 1")))
            assert engine.pool.checkedout() == 1
        finally:
            finish.set()
            with pytest.raises(asyncio.CancelledError):
                await task
            await execution.drain()
        assert engine.pool.checkedout() == 0
        assert await execution.session(lambda db: db.get(Match, match.id).slug) == "demo"

    asyncio.run(exercise())
