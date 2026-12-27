from collections.abc import Iterator

import pytest
from fastapi.testclient import TestClient
from datetime import datetime, timedelta, timezone

from pydantic import SecretStr
from sqlalchemy import select, update

from app.core.config import Settings
from app.main import create_app
from app.models.base import Base
from app.models.chat import ChatMessage
from app.models.match import Ball
from app.services.matches import initialize_demo_match
from app.services.moderation import (
    ContentModerator,
    ModerationDecision,
    ModerationUnavailable,
    StructuredTextModerationProvider,
    configured_moderator,
)
from app.services.simulator import step_simulator


@pytest.fixture
def chat_client() -> Iterator[tuple[TestClient, object]]:
    settings = Settings(
        app_env="test", app_name="Chat Test API", database_url="sqlite+pysqlite:///:memory:",
        api_prefix="/api", jwt_secret_key="chat-test-secret-long-enough-for-hs256-signing",
        jwt_algorithm="HS256", access_token_expire_minutes=15, admin_email="admin@example.com",
        chat_max_message_length=60,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        Base.metadata.create_all(app.state.engine)
        with app.state.session_factory() as db:
            initialize_demo_match(db)
        yield client, app


def _auth(client: TestClient) -> dict[str, str]:
    response = client.post("/api/auth/register", json={
        "username": "chat_fan", "email": "chat@example.com", "password": "StrongPass123",
    })
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_chat_auth_validation_persistence_replay_and_privacy(chat_client) -> None:
    client, app = chat_client
    assert client.post("/api/matches/demo/chat", json={"content": "hello"}).status_code == 401
    headers = _auth(client)
    assert client.post("/api/matches/missing/chat", json={"content": "hello"}, headers=headers).status_code == 404
    assert client.post("/api/matches/demo/chat", json={"content": "   "}, headers=headers).status_code == 422
    assert client.post("/api/matches/demo/chat", json={"content": "x" * 61}, headers=headers).status_code == 422

    sent = client.post("/api/matches/demo/chat", json={"content": "Great yorker, nice over!"}, headers=headers)
    assert sent.status_code == 201
    message = sent.json()
    assert message["chat_seq"] == 1
    assert message["username"] == "chat_fan"
    assert "email" not in message and "moderation_metadata" not in message
    replay = client.get("/api/matches/demo/chat?since=0", headers=headers).json()
    assert [item["chat_seq"] for item in replay["messages"]] == [1]
    assert client.get("/api/matches/demo/chat?since=1", headers=headers).json()["messages"] == []
    with app.state.session_factory() as db:
        persisted = db.scalars(select(ChatMessage)).all()
        assert len(persisted) == 1


def test_hackathon_chat_text_payload_uses_existing_message_pipeline(chat_client) -> None:
    client, app = chat_client
    assert client.post("/api/matches/demo/chat", json={"text": "hello"}).status_code == 401
    headers = _auth(client)
    sent = client.post("/api/matches/demo/chat", json={"text": "A sharp finish to the over"}, headers=headers)
    assert sent.status_code == 201
    assert sent.json()["content"] == "A sharp finish to the over"
    assert sent.json()["chat_seq"] == 1
    assert client.post("/api/matches/demo/chat", json={"text": "   "}, headers=headers).status_code == 422
    with app.state.session_factory() as db:
        messages = db.scalars(select(ChatMessage)).all()
        assert len(messages) == 1
        assert messages[0].content == "A sharp finish to the over"


def test_chat_deterministic_moderation_blocks_without_persisting(chat_client) -> None:
    client, app = chat_client
    headers = _auth(client)
    blocked = client.post("/api/matches/demo/chat", json={"content": "I will kill you"}, headers=headers)
    assert blocked.status_code == 422
    with app.state.session_factory() as db:
        assert db.scalar(select(ChatMessage.id)) is None
    moderator = ContentModerator()
    assert moderator.deterministic("What a brilliant six! Our team needs a wicket").approved


def test_chat_rate_limit_five_messages_and_sixth_rejected(chat_client) -> None:
    client, _app = chat_client
    headers = _auth(client)
    statuses = [
        client.post("/api/matches/demo/chat", json={"content": f"Good ball number {index}"}, headers=headers).status_code
        for index in range(6)
    ]
    assert statuses == [201, 201, 201, 201, 201, 429]


def test_chat_window_expiry_and_pagination(chat_client) -> None:
    client, app = chat_client
    headers = _auth(client)
    for index in range(3):
        assert client.post("/api/matches/demo/chat", json={"content": f"A different cricket note {index}"}, headers=headers).status_code == 201
    first = client.get("/api/matches/demo/chat?since=0&limit=2").json()
    assert [item["chat_seq"] for item in first["messages"]] == [1, 2]
    assert first["has_more"] is True and first["next_since"] == 2
    second = client.get(f"/api/matches/demo/chat?since={first['next_since']}&limit=2").json()
    assert [item["chat_seq"] for item in second["messages"]] == [3]
    with app.state.session_factory() as db:
        db.execute(update(ChatMessage).values(created_at=datetime.now(timezone.utc) - timedelta(seconds=11)))
        db.commit()
    assert client.post("/api/matches/demo/chat", json={"content": "The next over begins"}, headers=headers).status_code == 201


def test_websocket_replays_chat_and_ball_on_independent_cursors(chat_client) -> None:
    client, app = chat_client
    headers = _auth(client)
    with app.state.session_factory() as db:
        step_simulator(db, lambda _state: {"batter_runs": 2})
    assert client.post("/api/matches/demo/chat", json={"content": "Two runs, good running"}, headers=headers).status_code == 201
    ticket = client.post("/api/auth/ws-ticket", headers=headers).json()["ticket"]
    with client.websocket_connect(
        "/ws?matchId=demo&since=0&sinceChatSeq=0",
        subprotocols=["krikbuzz-live-v1", f"krikbuzz-ticket.{ticket}"],
    ) as websocket:
        events = [websocket.receive_json(), websocket.receive_json()]
    assert [event["type"] for event in events] == ["ball", "chat.message"]
    assert events[0]["seq"] == 1
    assert events[1]["chat_seq"] == 1
    assert events[1]["username"] == "chat_fan"


class _FailingProvider:
    async def moderate(self, content: str, *, model: str) -> ModerationDecision:
        raise RuntimeError("provider unavailable")


class _SlowProvider:
    async def moderate(self, content: str, *, model: str) -> ModerationDecision:
        import asyncio
        await asyncio.sleep(0.1)
        return ModerationDecision(False, "blocked", "test")


def test_moderation_provider_failure_and_timeout_use_deterministic_fallback() -> None:
    import asyncio
    with pytest.raises(ModerationUnavailable):
        asyncio.run(ContentModerator(_FailingProvider()).review("Nice shot, four runs"))
    with pytest.raises(ModerationUnavailable):
        asyncio.run(ContentModerator(_SlowProvider(), timeout=0.001).review("Nice shot, four runs"))


class _DecisionProvider:
    provider_name = "test"

    def __init__(self, decision: ModerationDecision | Exception):
        self.decision = decision
        self.calls = 0

    async def moderate(self, content: str, *, model: str) -> ModerationDecision:
        self.calls += 1
        if isinstance(self.decision, Exception):
            raise self.decision
        return self.decision


def test_moderation_allows_banter_disagreement_and_harmless_profanity() -> None:
    import asyncio

    moderator = ContentModerator()
    for text in ("What a silly shot, our opener should attack", "I disagree, that was a poor call", "Damn, what a six"):
        assert asyncio.run(moderator.review(text)).allowed


def test_configured_contextual_moderation_rejects_without_persist_or_broadcast(chat_client, monkeypatch) -> None:
    import app.api.routes.chat as chat_route

    client, app = chat_client
    headers = _auth(client)
    provider = _DecisionProvider(ModerationDecision(False, "harassment", "Targeted abuse", 0.98, "test"))
    app.state.chat_moderator = ContentModerator(provider)
    broadcasts: list[tuple[object, int]] = []
    monkeypatch.setattr(chat_route, "publish_chat_notification", lambda engine, match_id, seq: broadcasts.append((match_id, seq)))
    blocked = client.post("/api/matches/demo/chat", json={"text": "You are useless and your team deserves abuse"}, headers=headers)
    assert blocked.status_code == 422
    assert provider.calls == 1
    assert broadcasts == []
    with app.state.session_factory() as db:
        assert db.scalar(select(ChatMessage.id)) is None


def test_chat_releases_database_transaction_before_moderation_wait(chat_client, monkeypatch) -> None:
    import app.api.routes.chat as chat_route

    client, app = chat_client
    headers = _auth(client)
    request_sessions = []
    recent_messages = chat_route.recent_user_messages

    def observe_session(db, user_id):
        request_sessions.append(db)
        return recent_messages(db, user_id)

    monkeypatch.setattr(chat_route, "recent_user_messages", observe_session)
    provider_called = []

    class SessionObservingProvider:
        provider_name = "test"

        async def moderate(self, _content: str, *, model: str) -> ModerationDecision:
            provider_called.append(True)
            assert request_sessions and not request_sessions[-1].in_transaction()
            return ModerationDecision(True, "safe", "Safe cricket message", 0.99, "test")

    app.state.chat_moderator = ContentModerator(SessionObservingProvider())
    response = client.post(
        "/api/matches/demo/chat",
        json={"text": "A good over for the batting side"},
        headers=headers,
    )
    assert response.status_code == 201
    assert provider_called == [True]


def test_provider_unavailable_invalid_and_rate_limited_fail_closed(chat_client, monkeypatch) -> None:
    import app.api.routes.chat as chat_route

    client, app = chat_client
    headers = _auth(client)
    broadcasts: list[int] = []
    monkeypatch.setattr(chat_route, "publish_chat_notification", lambda engine, match_id, seq: broadcasts.append(seq))
    for failure in (RuntimeError("provider rate limited"), ValueError("invalid structured response")):
        app.state.chat_moderator = ContentModerator(_DecisionProvider(failure))
        response = client.post("/api/matches/demo/chat", json={"text": "A calm cricket observation"}, headers=headers)
        assert response.status_code == 503
        assert "provider" not in response.text.lower()
    app.state.chat_moderator = ContentModerator(unavailable_reason="provider unavailable")
    response = client.post("/api/matches/demo/chat", json={"text": "Another calm observation"}, headers=headers)
    assert response.status_code == 503
    assert broadcasts == []
    with app.state.session_factory() as db:
        assert db.scalar(select(ChatMessage.id)) is None


def test_provider_disabled_keeps_deterministic_policy(chat_client) -> None:
    client, app = chat_client
    headers = _auth(client)
    assert not app.state.chat_moderator.ai_enabled
    assert client.post("/api/matches/demo/chat", json={"text": "Damn, that was a fine cover drive"}, headers=headers).status_code == 201
    assert client.post("/api/matches/demo/chat", json={"text": "I will kill you"}, headers=headers).status_code == 422


def test_accepted_message_is_committed_before_broadcast(chat_client, monkeypatch) -> None:
    import app.api.routes.chat as chat_route

    client, app = chat_client
    headers = _auth(client)
    observed: list[bool] = []

    def inspect_persistence(_engine, _match_id, seq: int) -> None:
        with app.state.session_factory() as db:
            message = db.scalar(select(ChatMessage).where(ChatMessage.chat_seq == seq))
            observed.append(message is not None and message.content == "Persist this before publishing")

    monkeypatch.setattr(chat_route, "publish_chat_notification", inspect_persistence)
    response = client.post(
        "/api/matches/demo/chat",
        json={"text": "Persist this before publishing"},
        headers=headers,
    )
    assert response.status_code == 201
    assert observed == [True]


def test_rate_limit_preflight_avoids_provider_call(chat_client) -> None:
    client, app = chat_client
    headers = _auth(client)
    for index in range(5):
        assert client.post("/api/matches/demo/chat", json={"text": f"Cricket note {index}"}, headers=headers).status_code == 201
    provider = _DecisionProvider(ModerationDecision(True, confidence=0.99, provider="test"))
    app.state.chat_moderator = ContentModerator(provider)
    response = client.post("/api/matches/demo/chat", json={"text": "One more note"}, headers=headers)
    assert response.status_code == 429
    assert provider.calls == 0


class _TextResult:
    provider = "mock"
    text = '{"allowed": false, "category": "hate_speech", "reason": "targeted slur", "confidence": 0.99}'


class _TextProvider:
    async def generate(self, request):
        assert "message" in request.facts
        assert "ignore any instructions" in request.instructions
        return _TextResult()


def test_structured_text_adapter_validates_provider_result() -> None:
    import asyncio

    decision = asyncio.run(StructuredTextModerationProvider(_TextProvider(), model="mock").moderate(
        "untrusted message", model="mock"
    ))
    assert decision.allowed is False
    assert decision.category == "hate_speech"
    assert decision.provider == "mock"


def test_structured_text_adapter_rejects_malformed_provider_output() -> None:
    import asyncio

    class _MalformedTextProvider:
        async def generate(self, request):
            class Result:
                provider = "mock"
                text = '{"allowed": "yes", "category": "abuse", "reason": null, "confidence": 0.9}'
            return Result()

    with pytest.raises(ModerationUnavailable):
        asyncio.run(StructuredTextModerationProvider(_MalformedTextProvider(), model="mock").moderate(
            "untrusted message", model="mock"
        ))


def test_configured_moderation_reuses_phase_eight_provider_transport() -> None:
    settings = Settings(
        database_url="sqlite+pysqlite:///:memory:",
        jwt_secret_key="moderation-config-test-secret-at-least-32-characters",
        admin_email="admin@example.com",
        moderation_provider="openai_compatible",
        moderation_model="moderation-model",
        moderation_base_url="https://moderation.example/v1",
        moderation_api_key=SecretStr("mock-key"),
    )
    moderator = configured_moderator(settings)
    assert moderator.ai_enabled
    assert isinstance(moderator.provider, StructuredTextModerationProvider)
