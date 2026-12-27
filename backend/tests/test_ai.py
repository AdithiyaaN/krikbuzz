from collections.abc import Iterator
import urllib.error
import json

import asyncio
import pytest
from pydantic import SecretStr
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from app.core.config import Settings
from app.main import create_app
from app.models.ai import Commentary, CommentaryCursor
from app.models.base import Base
from app.models.match import Innings, Match
from app.services.ai import (
    GenerationRequest,
    GenerationResponse,
    OpenAICompatibleProvider,
    ProviderUnavailable,
    create_ask_text_provider,
    create_text_provider,
)
from app.services.ask_match import answer_has_field_grounded_numbers
from app.services.commentary import (
    claim_commentary_job,
    deterministic_commentary,
    process_one_commentary_job,
    scan_for_commentary_jobs,
)
from app.services.matches import initialize_demo_match
from app.services.simulator import step_simulator


@pytest.fixture
def ai_client() -> Iterator[tuple[TestClient, object]]:
    settings = Settings(
        app_env="test", app_name="AI Test API", database_url="sqlite+pysqlite:///:memory:",
        api_prefix="/api", jwt_secret_key="ai-test-secret-long-enough-for-hs256-signing",
        jwt_algorithm="HS256", access_token_expire_minutes=15, admin_email="admin@example.com",
        ai_provider="none", ai_model="", ai_ask_rate_limit=3,
        ai_commentary_min_partnership_runs=5,
    )
    app = create_app(settings)
    with TestClient(app) as client:
        Base.metadata.create_all(app.state.engine)
        with app.state.session_factory() as db:
            initialize_demo_match(db)
        yield client, app


def _auth(client: TestClient) -> dict[str, str]:
    response = client.post("/api/auth/register", json={
        "username": "ai_fan", "email": "ai@example.com", "password": "StrongPass123",
    })
    assert response.status_code == 201
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def test_commentary_jobs_are_created_after_persisted_delivery_and_are_idempotent(ai_client) -> None:
    _client, app = ai_client
    with app.state.session_factory() as db:
        ball = step_simulator(db, lambda _state: {"batter_runs": 4})
        assert ball is not None
        settings = app.state.settings
        assert scan_for_commentary_jobs(app.state.session_factory, settings) == 1
        assert scan_for_commentary_jobs(app.state.session_factory, settings) == 0
        job = db.scalar(select(Commentary).where(Commentary.ball_id == ball.id))
        assert job is not None and job.generation_status == "pending"
        assert job.commentary_seq is None


def test_commentary_worker_completes_fallback_and_replay_is_persisted(ai_client) -> None:
    client, app = ai_client
    with app.state.session_factory() as db:
        ball = step_simulator(db, lambda _state: {"batter_runs": 6})
        assert ball is not None
    scan_for_commentary_jobs(app.state.session_factory, app.state.settings)
    assert asyncio.run(process_one_commentary_job(app.state.session_factory, None, app.state.settings, worker_id="test-worker"))
    replay = client.get("/api/matches/demo/commentary?since=0").json()
    assert replay["latest_commentary_seq"] == 1
    assert replay["commentary"][0]["commentary_type"] == "boundary"
    assert replay["commentary"][0]["content"].startswith("A six at")
    assert replay["commentary"][0]["provider"] == "deterministic"


def test_commentary_uses_separate_websocket_event_and_cursor(ai_client) -> None:
    client, app = ai_client
    headers = _auth(client)
    with app.state.session_factory() as db:
        ball = step_simulator(db, lambda _state: {"batter_runs": 4})
        assert ball is not None
    scan_for_commentary_jobs(app.state.session_factory, app.state.settings)
    asyncio.run(process_one_commentary_job(app.state.session_factory, None, app.state.settings, worker_id="ws-worker"))
    ticket = client.post("/api/auth/ws-ticket", headers=headers).json()["ticket"]
    with client.websocket_connect(
        "/ws?matchId=demo&since=0&sinceCommentarySeq=0",
        subprotocols=["krikbuzz-live-v1", f"krikbuzz-ticket.{ticket}"],
    ) as websocket:
        events = [websocket.receive_json(), websocket.receive_json()]
    assert [event["type"] for event in events] == ["ball", "ai.commentary"]
    assert events[0]["seq"] == 1
    assert events[1]["commentary_seq"] == 1


def test_every_delivery_gets_one_commentary_job_and_line(ai_client) -> None:
    client, app = ai_client
    delivery_inputs = (
        {"batter_runs": 0}, {"batter_runs": 1}, {"batter_runs": 2}, {"batter_runs": 4},
        {"batter_runs": 6},
        lambda state: {"wicket": {"dismissal": "bowled", "dismissed_batter_id": state.striker_id}},
        {"wide_runs": 1}, {"is_no_ball": True}, {"bye_runs": 1}, {"leg_bye_runs": 1},
    )
    persisted_ball_ids = []
    for delivery_input in delivery_inputs:
        with app.state.session_factory() as db:
            ball = step_simulator(db, lambda state, value=delivery_input: value(state) if callable(value) else value)
            assert ball is not None
            persisted_ball_ids.append(ball.id)
        assert scan_for_commentary_jobs(app.state.session_factory, app.state.settings) == 1
        assert asyncio.run(process_one_commentary_job(
            app.state.session_factory, None, app.state.settings, worker_id="delivery-coverage"
        ))

    with app.state.session_factory() as db:
        balls = db.scalars(select(Commentary).order_by(Commentary.commentary_seq)).all()
        assert len(balls) == len(persisted_ball_ids)
        assert [row.commentary_seq for row in balls] == list(range(1, len(persisted_ball_ids) + 1))
        assert len({row.ball_id for row in balls}) == len(persisted_ball_ids)
        assert all(row.generation_status == "completed" and row.content for row in balls)
        assert {row.commentary_type for row in balls} >= {
            "dot", "runs", "boundary", "wicket", "wide", "no_ball", "bye", "leg_bye"
        }
    replay = client.get("/api/matches/demo/commentary?since=0&limit=20").json()
    assert [item["commentary_seq"] for item in replay["commentary"]] == list(range(1, 11))
    assert {item["ball_id"] for item in replay["commentary"]} == {str(ball_id) for ball_id in persisted_ball_ids}


def test_ball_websocket_delivery_does_not_wait_for_commentary_worker(ai_client) -> None:
    client, app = ai_client
    headers = _auth(client)
    with app.state.session_factory() as db:
        ball = step_simulator(db, lambda _state: {"batter_runs": 1})
        assert ball is not None
    ticket = client.post("/api/auth/ws-ticket", headers=headers).json()["ticket"]
    with client.websocket_connect(
        "/ws?matchId=demo&since=0&sinceCommentarySeq=0",
        subprotocols=["krikbuzz-live-v1", f"krikbuzz-ticket.{ticket}"],
    ) as websocket:
        event = websocket.receive_json()
    assert event["type"] == "ball" and event["seq"] == ball.seq
    assert client.get("/api/matches/demo/commentary?since=0").json()["commentary"] == []
    scan_for_commentary_jobs(app.state.session_factory, app.state.settings)
    assert asyncio.run(process_one_commentary_job(
        app.state.session_factory, None, app.state.settings, worker_id="after-ball-websocket"
    ))
    assert client.get("/api/matches/demo/commentary?since=0").json()["commentary"][0]["ball_id"] == str(ball.id)


class _SlowProvider:
    provider_name = "fake"
    model_name = "fake-model"

    async def generate(self, _request):
        await asyncio.sleep(0.05)
        return GenerationResponse(text="delayed", provider=self.provider_name, model=self.model_name)


class _GroundedCommentaryProvider:
    provider_name = "mock-commentary"
    model_name = "mock-model"

    async def generate(self, _request):
        return GenerationResponse(
            text="The batter takes a single to keep the innings moving.",
            provider=self.provider_name,
            model=self.model_name,
        )


class _HallucinatingProvider:
    async def generate(self, _request):
        return GenerationResponse(text="The score is 999 for sure.", provider="fake", model="fake-model")


class _FixedAnswerProvider:
    def __init__(self, answer: str):
        self.answer = answer

    async def generate(self, _request):
        return GenerationResponse(text=self.answer, provider="fake", model="fake-model")


def test_commentary_provider_timeout_is_retried_without_blocking_delivery(ai_client) -> None:
    _client, app = ai_client
    with app.state.session_factory() as db:
        ball = step_simulator(db, lambda _state: {"batter_runs": 4})
        assert ball is not None
    scan_for_commentary_jobs(app.state.session_factory, app.state.settings)
    app.state.settings.ai_request_timeout_seconds = 0.001
    assert asyncio.run(process_one_commentary_job(app.state.session_factory, _SlowProvider(), app.state.settings, worker_id="timeout"))
    with app.state.session_factory() as db:
        job = db.scalar(select(Commentary).where(Commentary.ball_id == ball.id))
        assert job is not None and job.generation_status == "pending"
        assert job.attempt_count == 1 and job.last_error == "provider_error"
        # A subsequent delivery remains independent of the provider timeout.
        next_ball = step_simulator(db, lambda _state: {"batter_runs": 1})
        assert next_ball is not None and next_ball.seq > ball.seq


def test_mocked_commentary_provider_completes_persisted_delivery(ai_client) -> None:
    client, app = ai_client
    with app.state.session_factory() as db:
        ball = step_simulator(db, lambda _state: {"batter_runs": 1})
        assert ball is not None
    assert scan_for_commentary_jobs(app.state.session_factory, app.state.settings) == 1
    assert asyncio.run(process_one_commentary_job(
        app.state.session_factory, _GroundedCommentaryProvider(), app.state.settings, worker_id="mock-ai"
    ))
    replay = client.get("/api/matches/demo/commentary?since=0").json()["commentary"]
    assert len(replay) == 1
    assert replay[0]["ball_id"] == str(ball.id)
    assert replay[0]["content"] == "The batter takes a single to keep the innings moving."
    assert replay[0]["provider"] == "mock-commentary"


def test_ask_match_requires_auth_and_answers_from_persisted_data(ai_client) -> None:
    client, app = ai_client
    assert client.post("/api/matches/demo/ask", json={"question": "What is the score?"}).status_code == 401
    headers = _auth(client)
    assert client.post("/api/matches/missing/ask", json={"question": "What is the score?"}, headers=headers).status_code == 404
    with app.state.session_factory() as db:
        step_simulator(db, lambda _state: {"batter_runs": 4})
        step_simulator(db, lambda _state: {"batter_runs": 2})
    score = client.post("/api/matches/demo/ask", json={"question": "What is the current score?"}, headers=headers)
    assert score.status_code == 200
    assert "6/0" in score.json()["answer"]
    assert score.json()["provider"] == "deterministic"
    rate = client.post("/api/matches/demo/ask", json={"question": "What is the run rate?"}, headers=headers)
    assert rate.status_code == 200 and "run rate" in rate.json()["answer"]
    unsupported = client.post("/api/matches/demo/ask", json={"question": "What is the weather forecast?"}, headers=headers)
    assert unsupported.status_code == 200 and "can answer questions" in unsupported.json()["answer"]
    limited = client.post("/api/matches/demo/ask", json={"question": "Who is bowling?"}, headers=headers)
    assert limited.status_code == 429


def test_ask_match_releases_database_transaction_before_provider_wait(ai_client, monkeypatch) -> None:
    client, app = ai_client
    headers = _auth(client)
    with app.state.session_factory() as db:
        step_simulator(db, lambda _state: {"batter_runs": 4})
        step_simulator(db, lambda _state: {"batter_runs": 2})
    db_sessions = []
    from app.api.routes import ai as ai_routes

    retrieve = ai_routes.retrieve_answer_facts

    def observe_session(db, match, question):
        db_sessions.append(db)
        return retrieve(db, match, question)

    monkeypatch.setattr(ai_routes, "retrieve_answer_facts", observe_session)
    provider_called: list[bool] = []

    class PoolObservingProvider:
        async def generate(self, _request):
            provider_called.append(True)
            assert db_sessions and not db_sessions[-1].in_transaction()
            return GenerationResponse(
                text="The score is 6/0 after 0.2 overs in innings 1.",
                provider="pool-observer",
                model="test",
            )

    app.state.ask_text_provider = PoolObservingProvider()
    response = client.post(
        "/api/matches/demo/ask",
        json={"question": "What is the current score?"},
        headers=headers,
    )
    assert response.status_code == 200
    assert provider_called == [True]
    assert len(db_sessions) == 1


def test_ask_provider_configuration_is_independent_from_commentary(ai_client) -> None:
    _client, app = ai_client
    settings = app.state.settings
    settings.ask_ai_provider = "openai_compatible"
    settings.ask_ai_model = "openai/gpt-oss-20b"
    settings.ask_ai_base_url = "https://api.groq.com/openai/v1"
    settings.ask_ai_api_key = SecretStr("test-groq-key")
    ask_provider = create_ask_text_provider(settings)
    assert isinstance(ask_provider, OpenAICompatibleProvider)
    assert ask_provider.model_name == "openai/gpt-oss-20b"
    assert ask_provider.base_url == "https://api.groq.com/openai/v1"
    assert ask_provider.timeout == settings.ask_ai_request_timeout_seconds
    assert create_text_provider(settings) is None


def test_groq_compatible_adapter_accepts_mocked_chat_completion(ai_client, monkeypatch) -> None:
    _client, _app = ai_client
    provider = OpenAICompatibleProvider(
        model="openai/gpt-oss-20b", api_key="test-groq-key", base_url="https://api.groq.com/openai/v1", timeout=3,
    )
    captured = {}

    class MockResponse:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self, _limit):
            return b'{"choices":[{"message":{"content":"The persisted score is 1/0."}}]}'

    def mock_request(request, *, timeout):
        captured["url"] = request.full_url
        captured["authorization"] = request.get_header("Authorization")
        captured["user_agent"] = request.get_header("User-agent")
        captured["payload"] = json.loads(request.data)
        captured["timeout"] = timeout
        return MockResponse()

    monkeypatch.setattr("app.services.ai.urllib.request.urlopen", mock_request)
    result = asyncio.run(provider.generate(GenerationRequest(
        task="ask_match", instructions="Use only facts.", facts={"score": "1/0"},
    )))
    assert captured["url"] == "https://api.groq.com/openai/v1/chat/completions"
    assert captured["authorization"] == "Bearer test-groq-key"
    assert captured["user_agent"] == "OpenAI/Python"
    assert captured["payload"]["model"] == "openai/gpt-oss-20b"
    assert captured["timeout"] == 3
    assert result.text == "The persisted score is 1/0."
    assert (result.provider, result.model) == ("openai_compatible", "openai/gpt-oss-20b")


@pytest.mark.parametrize("status", [401, 429])
def test_openai_compatible_provider_sanitizes_auth_and_rate_limit_errors(ai_client, monkeypatch, status) -> None:
    _client, _app = ai_client
    provider = OpenAICompatibleProvider(
        model="openai/gpt-oss-20b", api_key="never-log-this", base_url="https://api.groq.com/openai/v1", timeout=1,
    )

    def fail_request(*_args, **_kwargs):
        raise urllib.error.HTTPError("https://api.groq.com", status, "private response", {}, None)

    monkeypatch.setattr("app.services.ai.urllib.request.urlopen", fail_request)
    with pytest.raises(ProviderUnavailable) as error:
        provider._generate_sync(GenerationRequest(task="ask_match", instructions="Use facts.", facts={"score": "1/0"}))
    assert "never-log-this" not in str(error.value)
    assert "private response" not in str(error.value)
    assert f"HTTP {status}" in str(error.value)


def test_ask_match_provider_timeout_uses_explicit_deterministic_fallback(ai_client) -> None:
    client, app = ai_client
    app.state.settings.ai_ask_rate_limit = 20
    app.state.settings.ask_ai_request_timeout_seconds = 0.001
    headers = _auth(client)
    with app.state.session_factory() as db:
        step_simulator(db, lambda _state: {"batter_runs": 4})
    app.state.ask_text_provider = _SlowProvider()
    response = client.post("/api/matches/demo/ask", json={"question": "What is the current score?"}, headers=headers)
    assert response.status_code == 200
    assert response.json()["provider"] == "deterministic"
    assert "4/0" in response.json()["answer"]


def test_ask_match_reports_missing_persisted_innings_and_rejects_oversized_question(ai_client) -> None:
    client, _app = ai_client
    headers = _auth(client)
    missing = client.post("/api/matches/demo/ask", json={"question": "What is the current score?"}, headers=headers)
    assert missing.status_code == 200
    assert "no persisted innings data" in missing.json()["answer"]
    oversized = client.post("/api/matches/demo/ask", json={"question": "x" * 501}, headers=headers)
    assert oversized.status_code == 422


def test_ask_match_rejects_hallucinated_numeric_answer_and_uses_fallback(ai_client) -> None:
    client, app = ai_client
    headers = _auth(client)
    with app.state.session_factory() as db:
        step_simulator(db, lambda _state: {"batter_runs": 2})
    app.state.ask_text_provider = _HallucinatingProvider()
    response = client.post("/api/matches/demo/ask", json={"question": "What is the current score?"}, headers=headers)
    assert response.status_code == 200
    assert "999" not in response.json()["answer"]
    assert response.json()["provider"] == "deterministic"


def test_ask_match_validates_numeric_claims_against_their_specific_fields(ai_client) -> None:
    client, app = ai_client
    app.state.settings.ai_ask_rate_limit = 20
    headers = _auth(client)
    with app.state.session_factory() as db:
        step_simulator(db, lambda _state: {"batter_runs": 4})
        step_simulator(db, lambda _state: {"batter_runs": 2})

    app.state.ask_text_provider = _FixedAnswerProvider("The score is 6/0 after 0.2 overs in innings 1.")
    valid = client.post("/api/matches/demo/ask", json={"question": "What is the current score?"}, headers=headers)
    assert valid.status_code == 200 and valid.json()["provider"] == "fake"

    app.state.ask_text_provider = _FixedAnswerProvider("The score is 0/6 after 0.2 overs in innings 1.")
    wrong_score_wicket_context = client.post(
        "/api/matches/demo/ask", json={"question": "What is the current score?"}, headers=headers
    )
    assert wrong_score_wicket_context.status_code == 200
    assert wrong_score_wicket_context.json()["provider"] == "deterministic"

    app.state.ask_text_provider = _FixedAnswerProvider("6 wickets have fallen.")
    valid_number_wrong_field = client.post(
        "/api/matches/demo/ask", json={"question": "How many wickets have fallen?"}, headers=headers
    )
    assert valid_number_wrong_field.status_code == 200
    assert valid_number_wrong_field.json()["provider"] == "deterministic"

    app.state.ask_text_provider = _FixedAnswerProvider("The score is 6/0 after 0.2 overs in innings 9.")
    wrong_innings = client.post("/api/matches/demo/ask", json={"question": "What is the current score?"}, headers=headers)
    assert wrong_innings.status_code == 200 and wrong_innings.json()["provider"] == "deterministic"


def test_ask_match_player_and_bowler_claims_are_field_specific() -> None:
    facts = {
        "batter_statistics": {
            "batter-1": {"runs": 4, "balls_faced": 2, "strike_rate": 200.0},
            "batter-2": {"runs": 2, "balls_faced": 1, "strike_rate": 200.0},
        },
        "bowler_statistics": {
            "bowler-1": {"runs_conceded": 6, "wickets": 0, "legal_balls": 2, "economy": 18.0},
        },
    }
    assert answer_has_field_grounded_numbers("Batter ID 1 has 4 runs from 2 balls.", facts)
    assert not answer_has_field_grounded_numbers("Batter ID 2 has 4 runs from 1 ball.", facts)
    assert answer_has_field_grounded_numbers("Bowler ID 1 conceded 6 runs and took 0 wickets.", facts)
    assert not answer_has_field_grounded_numbers("Bowler ID 1 conceded 4 runs and took 0 wickets.", facts)
    assert not answer_has_field_grounded_numbers("The score is 6 wickets.", {"score": 6, "wickets": 0})
    assert not answer_has_field_grounded_numbers(
        "The run rate is 6 wickets.", {"run_rate": 6, "wickets": 0}
    )
    assert answer_has_field_grounded_numbers("That player statistic is unavailable.", {})


def test_ask_match_supports_chase_batting_bowling_over_and_partnership_facts(ai_client) -> None:
    client, app = ai_client
    app.state.settings.ai_ask_rate_limit = 20
    headers = _auth(client)
    with app.state.session_factory() as db:
        step_simulator(db, lambda _state: {"batter_runs": 4})
        match = db.scalar(select(Match).where(Match.slug == "demo"))
        assert match is not None and match.current_innings_id is not None
        innings = db.get(Innings, match.current_innings_id)
        assert innings is not None
        innings.target = 20
        db.commit()
        step_simulator(db, lambda _state: {"batter_runs": 2})
    questions = (
        ("How many runs does the batting team need?", "needs 14 runs"),
        ("What is the required run rate?", "required run rate"),
        ("Who is batting?", "striker and non-striker IDs"),
        ("Who is bowling?", "current bowler ID"),
        ("How many runs did the last over produce?", "produced 6 runs"),
        ("What are the partnership stats?", "added 6 runs"),
        ("How many boundaries have been scored?", "1 fours and 0 sixes"),
        ("What is the highest individual score?", "highest individual score is 6"),
    )
    for question, answer_fragment in questions:
        response = client.post("/api/matches/demo/ask", json={"question": question}, headers=headers)
        assert response.status_code == 200, response.text
        assert answer_fragment in response.json()["answer"]


def test_commentary_worker_recovers_expired_claim(ai_client) -> None:
    _client, app = ai_client
    with app.state.session_factory() as db:
        ball = step_simulator(db, lambda _state: {"batter_runs": 4})
        assert ball is not None
    scan_for_commentary_jobs(app.state.session_factory, app.state.settings)
    with app.state.session_factory() as db:
        job = db.scalar(select(Commentary).where(Commentary.ball_id == ball.id))
        assert job is not None
        job.generation_status = "processing"
        job.attempt_count = 1
        from datetime import datetime, timedelta, timezone
        job.locked_at = datetime.now(timezone.utc) - timedelta(minutes=5)
        job.locked_by = "dead-worker"
        db.commit()
        job_id = job.id
    claimed = claim_commentary_job(app.state.session_factory, worker_id="restarted-worker", lease_seconds=5)
    assert claimed == job_id
    with app.state.session_factory() as db:
        recovered = db.get(Commentary, job_id)
        assert recovered is not None and recovered.generation_status == "processing"
        assert recovered.locked_by == "restarted-worker" and recovered.attempt_count == 2


def test_commentary_retry_exhaustion_completes_with_deterministic_fallback(ai_client) -> None:
    _client, app = ai_client
    app.state.settings.ai_commentary_max_attempts = 2
    app.state.settings.ai_request_timeout_seconds = 0.001
    with app.state.session_factory() as db:
        ball = step_simulator(db, lambda _state: {"batter_runs": 4})
        assert ball is not None
    scan_for_commentary_jobs(app.state.session_factory, app.state.settings)
    for _ in range(2):
        assert asyncio.run(process_one_commentary_job(app.state.session_factory, _SlowProvider(), app.state.settings, worker_id="failing-provider"))
        with app.state.session_factory() as db:
            job = db.scalar(select(Commentary).where(Commentary.ball_id == ball.id))
            assert job is not None
            job.available_at = job.created_at
            db.commit()
    with app.state.session_factory() as db:
        job = db.scalar(select(Commentary).where(Commentary.ball_id == ball.id))
        assert job is not None
        assert job.generation_status == "completed"
        assert job.attempt_count == 2
        assert job.commentary_seq == 1 and job.content is not None
        assert job.provider == "deterministic"
