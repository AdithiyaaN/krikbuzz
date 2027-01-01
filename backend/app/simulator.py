import argparse
import logging
import signal
import socket
import threading
import time
from uuid import uuid4

from sqlalchemy import select, text
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from app.core.config import get_settings
from app.core.database import create_database_engine, create_session_factory
from app.core.logging import configure_logging
from app.models.match import Match
from app.services.simulator import DEFAULT_DELIVERY_INTERVAL_SECONDS, prepare_demo_state, step_simulator
from app.services.websocket import publish_ball_notification, publish_match_state_notification
from app.services.process_status import heartbeat, stop_heartbeat
from app.services.retention import CompletedCycleRetentionWorker

logger = logging.getLogger(__name__)
SIMULATOR_LOCK_KEY = "krikbuzz:simulator:demo"
LOCK_RETRY_INITIAL_SECONDS = 1.0
LOCK_RETRY_MAX_SECONDS = 30.0
MATCH_COMPLETION_DISPLAY_SECONDS = 5.0


def _try_acquire_controller_lock(engine: Engine):
    connection = engine.connect()
    try:
        acquired = bool(
            connection.scalar(
                text("SELECT pg_try_advisory_lock(hashtextextended(:lock_key, 0))"),
                {"lock_key": SIMULATOR_LOCK_KEY},
            )
        )
    except Exception:
        connection.close()
        raise
    if not acquired:
        connection.close()
        return None
    connection.commit()
    return connection


def simulator_controller_active(engine: Engine) -> bool:
    """Check for an existing owner without retaining the ownership lock."""
    if engine.dialect.name != "postgresql":
        return False
    connection = engine.connect()
    try:
        acquired = bool(
            connection.scalar(
                text("SELECT pg_try_advisory_lock(hashtextextended(:lock_key, 0))"),
                {"lock_key": SIMULATOR_LOCK_KEY},
            )
        )
        if acquired:
            connection.scalar(
                text("SELECT pg_advisory_unlock(hashtextextended(:lock_key, 0))"),
                {"lock_key": SIMULATOR_LOCK_KEY},
            )
            connection.commit()
        return not acquired
    finally:
        connection.close()


def _acquire_controller_lock(engine: Engine, stop: threading.Event):
    """Wait for exclusive simulator ownership, backing off while another owns it."""
    delay = LOCK_RETRY_INITIAL_SECONDS
    attempt = 0
    while not stop.is_set():
        attempt += 1
        try:
            connection = _try_acquire_controller_lock(engine)
        except SQLAlchemyError:
            logger.exception("Simulator could not connect while waiting for controller ownership")
            connection = None
        if connection is not None:
            logger.info("Demo simulator acquired controller ownership after %s attempt(s)", attempt)
            return connection
        logger.info(
            "Demo simulator controller lock is held; retrying in %.1f seconds (attempt %s)",
            delay,
            attempt,
        )
        if stop.wait(delay):
            break
        delay = min(delay * 2, LOCK_RETRY_MAX_SECONDS)
    return None


def run_simulator(
    engine: Engine,
    *,
    stop_event: threading.Event | None = None,
    delivery_interval: float = DEFAULT_DELIVERY_INTERVAL_SECONDS,
    completed_cycle_retention: int = 15,
) -> bool:
    """Run the demo controller until stopped, waiting for exclusive ownership."""
    if engine.dialect.name != "postgresql":
        raise RuntimeError("The demo simulator requires PostgreSQL advisory locks")
    stop = stop_event or threading.Event()
    # Keep the lock-acquisition retry policy independent of delivery processing.
    # No match state is prepared or changed until this process owns the lock.
    controller_connection = _acquire_controller_lock(engine, stop)
    if controller_connection is None:
        logger.info("Demo simulator shutdown requested before controller ownership")
        return False
    session_factory = create_session_factory(engine)
    instance_id = f"simulator:{socket.gethostname()}:{__import__('os').getpid()}:{uuid4().hex}"
    retention_worker = None
    logger.info("Demo simulator started")
    last_heartbeat = 0.0
    try:
        with session_factory() as db:
            match = prepare_demo_state(db)
        retention_worker = CompletedCycleRetentionWorker(
            session_factory,
            match.id,
            retention_limit=completed_cycle_retention,
        )
        retention_worker.start()
        # Also drain any backlog after a restart; cycle deletion runs off the
        # delivery loop and never shares a delivery transaction.
        retention_worker.request_cleanup()
        next_delivery = time.monotonic()
        while not stop.is_set():
            try:
                # Advisory locks are session-scoped. If a database disconnect
                # loses this connection, reacquire ownership before any more
                # deliveries can be written.
                try:
                    controller_connection.exec_driver_sql("SELECT 1")
                    controller_connection.commit()
                except SQLAlchemyError:
                    logger.warning("Simulator lock connection lost; checking controller ownership again")
                    try:
                        controller_connection.close()
                    except SQLAlchemyError:
                        pass
                    controller_connection = None
                    controller_connection = _acquire_controller_lock(engine, stop)
                    if controller_connection is None:
                        break
                if time.monotonic() - last_heartbeat >= 10:
                    heartbeat(session_factory, instance_id, "simulator")
                    last_heartbeat = time.monotonic()
                with session_factory() as db:
                    persisted_ball = step_simulator(db)
                if persisted_ball is None:
                    # A no-ball step means persisted lifecycle state advanced:
                    # innings break, completed cycle, or a new simulator cycle.
                    with session_factory() as db:
                        current_match = db.scalar(select(Match).where(Match.slug == "demo"))
                        if current_match is not None:
                            match_id = current_match.id
                            match_completed = current_match.status == "completed"
                        else:
                            match_id = None
                            match_completed = False
                    if match_id is not None:
                        publish_match_state_notification(engine, match_id)
                    if match_completed:
                        retention_worker.request_cleanup()
                        # Keep the completed result observable before the next
                        # continuous simulator cycle begins.
                        stop.wait(MATCH_COMPLETION_DISPLAY_SECONDS)
                    # Innings/cycle transition; immediately continue so the next
                    # delivery is not delayed by a full delivery interval.
                    continue
                # step_simulator's transaction has committed before returning.
                # Notifications are best-effort wakeups; PostgreSQL remains the
                # source of truth and listener reconnects perform catch-up.
                publish_ball_notification(engine, persisted_ball.match_id, persisted_ball.seq)
                next_delivery += delivery_interval
                stop.wait(max(0.0, next_delivery - time.monotonic()))
            except SQLAlchemyError:
                logger.exception("Demo simulator step failed; persisted state remains authoritative")
                next_delivery = time.monotonic() + min(delivery_interval, 1.0)
                stop.wait(min(delivery_interval, 1.0))
    finally:
        if retention_worker is not None:
            retention_worker.stop()
        try:
            stop_heartbeat(session_factory, instance_id)
        except SQLAlchemyError:
            logger.exception("Could not remove simulator heartbeat during shutdown")
        if controller_connection is not None:
            try:
                controller_connection.scalar(
                    text("SELECT pg_advisory_unlock(hashtextextended(:lock_key, 0))"),
                    {"lock_key": SIMULATOR_LOCK_KEY},
                )
            finally:
                controller_connection.close()
        logger.info("Demo simulator stopped")
    return True


def _initialize() -> None:
    settings = get_settings()
    engine = create_database_engine(settings, application_name="krikbuzz-simulator-init")
    try:
        with create_session_factory(engine)() as db:
            match = prepare_demo_state(db)
            logger.info("Demo match %s and its current prediction market are prepared", match.slug)
    finally:
        engine.dispose()


def _run() -> None:
    configure_logging()
    settings = get_settings()
    engine = create_database_engine(settings, application_name="krikbuzz-simulator")
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda _signum, _frame: stop.set())
    signal.signal(signal.SIGINT, lambda _signum, _frame: stop.set())
    try:
        run_simulator(
            engine,
            stop_event=stop,
            completed_cycle_retention=settings.match_cycle_retention_per_fixture,
        )
    finally:
        engine.dispose()


def main() -> None:
    configure_logging()
    parser = argparse.ArgumentParser(description="Krikbuzz Live demo match simulator")
    parser.add_argument("command", choices=("init-demo", "run"))
    args = parser.parse_args()
    if args.command == "init-demo":
        _initialize()
    else:
        _run()


if __name__ == "__main__":
    main()
