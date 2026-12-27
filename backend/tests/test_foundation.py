from collections.abc import Generator

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect
from pydantic import ValidationError
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import QueuePool, StaticPool

from app.core.config import Settings
from app.core.database import create_database_engine, get_db
from app.main import create_app
from app.models.base import Base


def test_application_startup_and_liveness() -> None:
    settings = Settings(
        app_env="test",
        app_name="Test API",
        database_url="sqlite+pysqlite:///:memory:",
        api_prefix="/api",
    )
    app = create_app(settings)

    with TestClient(app) as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readiness_succeeds_when_database_is_available() -> None:
    settings = Settings(
        app_env="test",
        app_name="Test API",
        database_url="sqlite+pysqlite:///:memory:",
        api_prefix="/api",
    )
    app = create_app(settings)

    with TestClient(app) as client:
        response = client.get("/api/health/ready")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_in_memory_sqlite_uses_shared_cross_thread_pool() -> None:
    settings = Settings(
        app_env="test",
        app_name="Test API",
        database_url="sqlite+pysqlite:///:memory:",
        api_prefix="/api",
    )
    app = create_app(settings)

    with TestClient(app) as client:
        assert isinstance(app.state.engine.pool, StaticPool)
        response = client.get("/api/health/ready")

    assert response.status_code == 200


def test_postgresql_pool_configuration_is_preserved() -> None:
    settings = Settings(
        app_env="test",
        app_name="Test API",
        database_url="postgresql+psycopg://test:test@localhost/test_db",
        api_prefix="/api",
    )

    engine = create_database_engine(settings)
    try:
        assert isinstance(engine.pool, QueuePool)
        assert engine.pool.size() == 5
        assert engine.pool._max_overflow == 10
        assert engine.pool._pre_ping is True
    finally:
        engine.dispose()


def test_readiness_fails_when_database_is_unavailable() -> None:
    settings = Settings(
        app_env="test",
        app_name="Test API",
        database_url="sqlite+pysqlite:////this-path-should-not-exist/krikbuzz.db",
        api_prefix="/api",
    )
    app = create_app(settings)

    with TestClient(app) as client:
        response = client.get("/api/health/ready")

    assert response.status_code == 503
    assert response.json()["detail"]["code"] == "database_unavailable"


def test_background_readiness_does_not_mistake_api_for_running_workers() -> None:
    settings = Settings(
        app_env="test",
        app_name="Test API",
        database_url="sqlite+pysqlite:///:memory:",
        api_prefix="/api",
    )
    app = create_app(settings)
    with TestClient(app) as client:
        Base.metadata.create_all(app.state.engine)
        response = client.get("/api/health/background")
    assert response.status_code == 503
    assert response.json()["detail"]["simulator"] == "not_running"
    assert response.json()["detail"]["commentary_workers"] == 0


def test_settings_load_and_validate_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("APP_ENV", "test")
    monkeypatch.setenv("APP_NAME", "Config Test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://user:pass@localhost/db")
    monkeypatch.setenv("API_PREFIX", "/v1/")

    settings = Settings(_env_file=None)
    assert settings.app_env == "test"
    assert settings.app_name == "Config Test"
    assert settings.database_url.startswith("postgresql+psycopg://")
    assert settings.api_prefix == "/v1"

    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            app_env="test",
            app_name="Invalid",
            database_url="sqlite://",
            api_prefix="v1",
        )


def test_production_rejects_development_secret_and_missing_origin() -> None:
    common = {
        "app_env": "production",
        "database_url": "postgresql+psycopg://user:password@db.example/krikbuzz",
        "admin_email": "ops@example.com",
    }
    with pytest.raises(ValidationError, match="JWT_SECRET_KEY"):
        Settings(**common, jwt_secret_key="replace-this-with-a-random-secret-key-please")
    with pytest.raises(ValidationError, match="ALLOWED_ORIGINS"):
        Settings(**common, jwt_secret_key="a-private-random-looking-production-key-456", allowed_origins=[])


def test_websocket_rejects_unapproved_origin_before_ticket_lookup() -> None:
    settings = Settings(
        app_env="test",
        app_name="Test API",
        database_url="sqlite+pysqlite:///:memory:",
        api_prefix="/api",
        allowed_origins=["https://frontend.example"],
    )
    app = create_app(settings)
    with TestClient(app) as client:
        with pytest.raises(WebSocketDisconnect) as error:
            with client.websocket_connect(
                "/ws?matchId=demo&since=0",
                headers={"Origin": "https://attacker.example"},
                subprotocols=["krikbuzz-live-v1"],
            ):
                pass
    assert getattr(error.value, "code", None) == 4403


def test_database_dependency_closes_session() -> None:
    engine = create_engine("sqlite+pysqlite:///:memory:")
    closed = {"value": False}

    class TrackingSession(Session):
        def close(self) -> None:
            closed["value"] = True
            super().close()

    session_factory = sessionmaker(bind=engine, class_=TrackingSession, autoflush=False)
    app = create_app(Settings(
        app_env="test",
        app_name="Test API",
        database_url="sqlite+pysqlite:///:memory:",
        api_prefix="/api",
    ))
    app.state.session_factory = session_factory

    class RequestStub:
        def __init__(self) -> None:
            self.app = app
            self.url = type("URLStub", (), {"path": "/test-session-cleanup"})()

    dependency: Generator = get_db(RequestStub())  # type: ignore[arg-type]
    session = next(dependency)
    assert session.is_active

    with pytest.raises(StopIteration):
        next(dependency)

    assert closed["value"]
    engine.dispose()


def test_importing_app_does_not_create_engine() -> None:
    from app.main import app as module_app

    assert not hasattr(module_app.state, "engine")
