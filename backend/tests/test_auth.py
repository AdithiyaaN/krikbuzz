from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import jwt
import pytest
from fastapi import HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.api.dependencies import get_current_user
from app.core.config import Settings
from app.main import create_app
from app.models.base import Base
from app.models.user import User
from app.services.users import bootstrap_admin


@pytest.fixture
def auth_client() -> Iterator[tuple[TestClient, object]]:
    settings = Settings(
        app_env="test",
        app_name="Auth Test API",
        database_url="sqlite+pysqlite:///:memory:",
        api_prefix="/api",
        jwt_secret_key="isolated-test-secret-that-is-long-enough-for-hs256",
        jwt_algorithm="HS256",
        access_token_expire_minutes=15,
        admin_email="admin@example.com",
    )
    app = create_app(settings)
    with TestClient(app) as client:
        Base.metadata.create_all(app.state.engine)
        yield client, app


def register(client: TestClient, **overrides: object):
    payload: dict[str, object] = {
        "username": "cricket_fan",
        "email": "Fan@Example.com",
        "password": "StrongPass123",
    }
    payload.update(overrides)
    return client.post("/api/auth/register", json=payload)


def test_registration_returns_profile_and_argon2_hash(auth_client) -> None:
    client, app = auth_client
    response = register(client)

    assert response.status_code == 201
    body = response.json()
    assert body["user"]["email"] == "fan@example.com"
    assert body["user"]["role"] == "fan"
    assert "hashed_password" not in body["user"]
    assert body["token_type"] == "bearer"

    with app.state.session_factory() as db:
        user = db.scalar(select(User).where(User.email == "fan@example.com"))
        assert user is not None
        assert user.hashed_password != "StrongPass123"
        assert user.hashed_password.startswith("$argon2id$")


def test_registration_rejects_duplicate_email_and_username(auth_client) -> None:
    client, _ = auth_client
    assert register(client).status_code == 201
    assert register(client, username="another_fan").status_code == 409
    assert register(client, email="other@example.com").status_code == 409


@pytest.mark.parametrize(
    "payload",
    [
        {"username": "fan_user", "email": "bad-email", "password": "StrongPass123"},
        {"username": "fan_user", "email": "fan@example.com", "password": "weak"},
    ],
)
def test_registration_rejects_invalid_email_and_weak_password(auth_client, payload) -> None:
    client, _ = auth_client
    response = client.post("/api/auth/register", json=payload)
    assert response.status_code == 422


def test_public_registration_cannot_assign_admin(auth_client) -> None:
    client, app = auth_client
    response = register(client, role="admin", email="admin@example.com")

    assert response.status_code == 422
    with app.state.session_factory() as db:
        assert db.scalar(select(User).where(User.email == "admin@example.com")) is None


def test_login_success_and_invalid_credentials(auth_client) -> None:
    client, _ = auth_client
    assert register(client).status_code == 201

    response = client.post(
        "/api/auth/login",
        json={"email": "FAN@example.com", "password": "StrongPass123"},
    )
    assert response.status_code == 200
    assert response.json()["access_token"]
    assert response.json()["token"] == response.json()["access_token"]
    assert response.json()["user"]["role"] == "fan"
    assert client.post(
        "/api/auth/login",
        json={"email": "fan@example.com", "password": "WrongPassword123"},
    ).status_code == 401
    assert client.post(
        "/api/auth/login",
        json={"email": "unknown@example.com", "password": "StrongPass123"},
    ).status_code == 401


def test_current_user_dependency_ends_read_transaction(auth_client) -> None:
    client, app = auth_client
    register_response = register(client)
    assert register_response.status_code == 201
    token = register_response.json()["access_token"]
    credentials = HTTPAuthorizationCredentials(scheme="Bearer", credentials=token)
    request = SimpleNamespace(app=app)

    with app.state.session_factory() as db:
        current_user = get_current_user(request, db, credentials)
        assert current_user.username == "cricket_fan"
        assert not db.in_transaction()
        assert current_user.email == "fan@example.com"


def test_hackathon_signup_contract_accepts_name_and_returns_public_fan_profile(auth_client) -> None:
    client, app = auth_client
    response = client.post(
        "/api/auth/signup",
        json={"email": "Hackathon.Fan@example.com", "password": "StrongPass123", "name": "match_fan"},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["token"]
    assert body["user"]["name"] == "match_fan"
    assert body["user"]["username"] == "match_fan"
    assert body["user"]["email"] == "hackathon.fan@example.com"
    assert body["user"]["role"] == "fan"
    assert "hashed_password" not in body["user"]
    assert "password" not in body["user"]

    with app.state.session_factory() as db:
        user = db.scalar(select(User).where(User.email == "hackathon.fan@example.com"))
        assert user is not None
        assert user.role == "user"
        assert user.username == "match_fan"


def test_hackathon_signup_contract_validation_and_existing_register_alias(auth_client) -> None:
    client, _ = auth_client
    assert client.post(
        "/api/auth/signup",
        json={"email": "contract@example.com", "password": "StrongPass123", "name": "contract_fan", "role": "admin"},
    ).status_code == 422
    assert client.post(
        "/api/auth/signup",
        json={"email": "contract@example.com", "password": "short", "name": "contract_fan"},
    ).status_code == 422
    assert client.post(
        "/api/auth/signup",
        json={"email": "contract@example.com", "password": "StrongPass123", "name": "contract_fan"},
    ).status_code == 201
    assert client.post(
        "/api/auth/signup",
        json={"email": "contract@example.com", "password": "StrongPass123", "name": "another_fan"},
    ).status_code == 409
    legacy = register(client, username="legacy_fan", email="legacy-contract@example.com")
    assert legacy.status_code == 201
    assert legacy.json()["access_token"]


def test_inactive_account_cannot_login_or_use_token(auth_client) -> None:
    client, app = auth_client
    token = register(client).json()["access_token"]
    with app.state.session_factory() as db:
        user = db.scalar(select(User).where(User.email == "fan@example.com"))
        assert user is not None
        user.is_active = False
        db.commit()

    assert client.post(
        "/api/auth/login",
        json={"email": "fan@example.com", "password": "StrongPass123"},
    ).status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


def test_me_requires_valid_bearer_token(auth_client) -> None:
    client, _ = auth_client
    token = register(client).json()["access_token"]
    assert client.get("/api/auth/me").status_code == 401
    assert client.get("/api/auth/me", headers={"Authorization": "Bearer not-a-token"}).status_code == 401
    response = client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.json()["username"] == "cricket_fan"
    assert response.json()["name"] == "cricket_fan"
    assert response.json()["role"] == "fan"


def test_expired_token_is_rejected(auth_client) -> None:
    client, app = auth_client
    register(client)
    with app.state.session_factory() as db:
        user = db.scalar(select(User).where(User.email == "fan@example.com"))
        assert user is not None
        expired_token = jwt.encode(
            {
                "sub": str(user.id),
                "exp": datetime.now(timezone.utc) - timedelta(minutes=1),
                "token_version": user.token_version,
            },
            app.state.settings.jwt_secret_key.get_secret_value(),
            algorithm=app.state.settings.jwt_algorithm,
        )
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {expired_token}"}).status_code == 401


def test_logout_increments_token_version_and_invalidates_token(auth_client) -> None:
    client, app = auth_client
    token = register(client).json()["access_token"]
    response = client.post("/api/auth/logout", headers={"Authorization": f"Bearer {token}"})
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
    assert client.get("/api/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401

    with app.state.session_factory() as db:
        user = db.scalar(select(User).where(User.email == "fan@example.com"))
        assert user is not None
        assert user.token_version == 1


def test_admin_role_requires_bootstrap_and_regular_user_is_forbidden(auth_client) -> None:
    client, app = auth_client
    response = register(client, email="admin@example.com")
    assert response.status_code == 201

    from app.api.dependencies import require_admin

    with app.state.session_factory() as db:
        user = db.scalar(select(User).where(User.email == "admin@example.com"))
        assert user is not None
        with pytest.raises(HTTPException) as error:
            require_admin(user)
        assert error.value.status_code == 403

        promoted = bootstrap_admin(db, str(app.state.settings.admin_email))
        assert promoted.role == "admin"
        assert require_admin(promoted) is promoted

        with pytest.raises(ValueError):
            bootstrap_admin(db, "other@example.com")


def test_invalid_jwt_algorithm_configuration_is_rejected() -> None:
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        Settings(
            _env_file=None,
            app_env="test",
            app_name="Test",
            database_url="sqlite+pysqlite:///:memory:",
            api_prefix="/api",
            jwt_secret_key="isolated-test-secret-that-is-long-enough-for-hs256",
            jwt_algorithm="none",
            access_token_expire_minutes=15,
            admin_email="admin@example.com",
        )


def test_database_admission_timeout_is_retryable_and_recovers(auth_client):
    client, app = auth_client
    execution = app.state.database
    execution.wait_seconds = .04

    async def exhaust_slots():
        count = 0
        while not execution.slots.locked():
            await execution.slots.acquire()
            count += 1
        return count

    count = client.portal.call(exhaust_slots)
    try:
        response = client.get("/api/matches")
        assert response.status_code == 503
        assert response.headers["retry-after"] == "1"
        assert not execution.active
    finally:
        for _ in range(count):
            client.portal.call(execution.slots.release)
    assert client.get("/api/matches").status_code == 200
