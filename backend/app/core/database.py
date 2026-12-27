from collections.abc import Generator
import threading
import time
import traceback
from typing import Any

from fastapi import Request
from sqlalchemy import Engine, create_engine, event
from sqlalchemy.exc import TimeoutError as SQLAlchemyPoolTimeout
from sqlalchemy.engine import make_url
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool, StaticPool

from app.core.config import Settings
from app.core.execution import request_context


class PoolDiagnostics:
    """Low-cardinality SQLAlchemy pool usage and connection hold metrics."""

    def __init__(self, engine: Engine, *, configured_size: int, configured_overflow: int):
        self.engine = engine
        self.configured_size = configured_size
        self.configured_overflow = configured_overflow
        self._lock = threading.Lock()
        self._checkout_count = 0
        self._checkin_count = 0
        self._timeout_count = 0
        self._peak_checked_out = 0
        self._wait_count = 0
        self._wait_total_ms = 0.0
        self._wait_max_ms = 0.0
        self._hold_total_ms = 0.0
        self._hold_max_ms = 0.0
        self._active_checkouts: dict[int, tuple[float, str, str, Any]] = {}
        event.listen(engine, "checkout", self._on_checkout)
        event.listen(engine, "checkin", self._on_checkin)

    def _on_checkout(self, _dbapi_connection: Any, record: Any, _proxy: Any) -> None:
        started = time.perf_counter()
        record.info["krikbuzz_checkout_started"] = started
        record.info["backend_pid"] = getattr(getattr(_dbapi_connection, "info", None), "backend_pid", None)
        context = request_context.get()
        if context:
            request_id, scope = context
            record.info["request_id"] = request_id
            record.info["krikbuzz_request_path"] = getattr(scope.get("route"), "path", None)
        frames = traceback.extract_stack(limit=20)
        application_frame = next(
            (frame for frame in reversed(frames[:-1]) if "/app/" in frame.filename),
            frames[-2],
        )
        origin = f"{application_frame.filename.rsplit('/app/', 1)[-1]}:{application_frame.lineno}:{application_frame.name}"
        with self._lock:
            self._checkout_count += 1
            self._active_checkouts[id(record)] = (started, threading.current_thread().name, origin, record.info)
            if hasattr(self.engine.pool, "checkedout"):
                self._peak_checked_out = max(self._peak_checked_out, self.engine.pool.checkedout())

    def _on_checkin(self, _dbapi_connection: Any, record: Any) -> None:
        started = record.info.pop("krikbuzz_checkout_started", None)
        record.info.pop("krikbuzz_request_path", None)
        record.info.pop("request_id", None)
        with self._lock:
            self._checkin_count += 1
            self._active_checkouts.pop(id(record), None)
            if started is not None:
                held_ms = (time.perf_counter() - started) * 1000
                self._hold_total_ms += held_ms
                self._hold_max_ms = max(self._hold_max_ms, held_ms)

    def record_timeout(self) -> None:
        with self._lock:
            self._timeout_count += 1

    def record_checkout_wait(self, elapsed_ms: float) -> None:
        with self._lock:
            self._wait_count += 1
            self._wait_total_ms += elapsed_ms
            self._wait_max_ms = max(self._wait_max_ms, elapsed_ms)

    def snapshot(self) -> dict[str, int | float | None]:
        pool = self.engine.pool
        checked_out = pool.checkedout() if hasattr(pool, "checkedout") else 0
        checked_in = pool.checkedin() if hasattr(pool, "checkedin") else 0
        with self._lock:
            count = self._checkin_count
            now = time.perf_counter()
            oldest = sorted(
                (
                    {
                        "age_ms": round((now - started) * 1000, 3),
                        "thread_name": thread_name,
                        "checkout_origin": origin,
                        "backend_pid": info.get("backend_pid"),
                        "request_id": info.get("request_id"),
                        "request_path": info.get("krikbuzz_request_path"),
                    }
                    for started, thread_name, origin, info in self._active_checkouts.values()
                ),
                key=lambda item: item["age_ms"],
                reverse=True,
            )[:10]
            return {
                "pool_size": pool.size() if hasattr(pool, "size") else None,
                "pool_overflow": pool.overflow() if hasattr(pool, "overflow") else None,
                "configured_pool_size": self.configured_size,
                "configured_max_overflow": self.configured_overflow,
                "configured_max_connections": self.configured_size + self.configured_overflow,
                "checked_out": checked_out,
                "peak_checked_out": self._peak_checked_out,
                "checked_in": checked_in,
                "checkout_count": self._checkout_count,
                "checkin_count": self._checkin_count,
                "pool_timeout_count": self._timeout_count,
                "checkout_wait_count": self._wait_count,
                "average_checkout_wait_ms": round(self._wait_total_ms / self._wait_count, 3) if self._wait_count else 0.0,
                "max_checkout_wait_ms": round(self._wait_max_ms, 3),
                "average_connection_hold_ms": round(self._hold_total_ms / count, 3) if count else 0.0,
                "max_connection_hold_ms": round(self._hold_max_ms, 3),
                "oldest_active_checkouts": oldest,
            }


class TimedQueuePool(QueuePool):
    """Measure time waiting for QueuePool checkout around SQLAlchemy's pool operation."""

    def _do_get(self):  # type: ignore[no-untyped-def]
        started = time.perf_counter()
        try:
            return super()._do_get()
        except SQLAlchemyPoolTimeout:
            diagnostics = getattr(self, "_krikbuzz_diagnostics", None)
            if diagnostics is not None:
                diagnostics.record_timeout()
            raise
        finally:
            diagnostics = getattr(self, "_krikbuzz_diagnostics", None)
            if diagnostics is not None:
                diagnostics.record_checkout_wait((time.perf_counter() - started) * 1000)


def create_database_engine(settings: Settings, *, application_name: str | None = None) -> Engine:
    url = make_url(settings.database_url)
    engine_options: dict[str, object] = {}

    if url.get_backend_name() == "postgresql":
        engine_options.update(
            poolclass=TimedQueuePool,
            pool_pre_ping=True,
            pool_size=settings.database_pool_size,
            max_overflow=settings.database_max_overflow,
            pool_timeout=settings.database_pool_timeout_seconds,
            pool_recycle=settings.database_pool_recycle_seconds,
        )
        if application_name:
            engine_options["connect_args"] = {"application_name": application_name}
    elif url.get_backend_name() == "sqlite":
        is_in_memory = url.database in (None, "", ":memory:")
        if is_in_memory:
            engine_options.update(
                poolclass=StaticPool,
                connect_args={"check_same_thread": False},
            )

    engine = create_engine(settings.database_url, **engine_options)
    if url.get_backend_name() == "postgresql":
        diagnostics = PoolDiagnostics(
            engine,
            configured_size=settings.database_pool_size,
            configured_overflow=settings.database_max_overflow,
        )
        engine._krikbuzz_pool_diagnostics = diagnostics  # type: ignore[attr-defined]
        engine.pool._krikbuzz_diagnostics = diagnostics  # type: ignore[attr-defined]
    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    return sessionmaker(bind=engine, class_=Session, autoflush=False, expire_on_commit=False)


def get_db(request: Request) -> Generator[Session, None, None]:
    session_factory: sessionmaker[Session] = request.app.state.session_factory
    db = session_factory()
    db.info["krikbuzz_request_path"] = request.url.path

    def attach_request_path(session: Session, _transaction: Any, connection: Any) -> None:
        connection.info["krikbuzz_request_path"] = session.info.get("krikbuzz_request_path")

    event.listen(db, "after_begin", attach_request_path)
    try:
        yield db
    finally:
        db.close()
