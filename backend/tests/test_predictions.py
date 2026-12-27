from collections.abc import Iterator
from datetime import datetime, timezone
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.config import Settings
from app.main import create_app
from app.models.base import Base
from app.models.match import Innings, Match, MatchCycle
from app.models.prediction import Prediction, PredictionMarket
from app.models.user import User
from app.predictions import PredictionBucket, score_prediction
from app.services.matches import initialize_demo_match
from app.services.predictions import settle_over_market
from app.services.simulator import prepare_demo_state, step_simulator


@pytest.fixture
def prediction_client() -> Iterator[tuple[TestClient, object]]:
    settings = Settings(
        app_env="test",
        app_name="Prediction Test API",
        database_url="sqlite+pysqlite:///:memory:",
        api_prefix="/api",
        jwt_secret_key="prediction-test-secret-long-enough-for-hs256",
        jwt_algorithm="HS256",
        access_token_expire_minutes=15,
        admin_email="admin@example.com",
    )
    app = create_app(settings)
    with TestClient(app) as client:
        Base.metadata.create_all(app.state.engine)
        yield client, app


def _prepare(app) -> tuple[Match, Innings, PredictionMarket]:
    with app.state.session_factory() as db:
        match = initialize_demo_match(db)
        match_id = match.id
    with app.state.session_factory() as db:
        match = prepare_demo_state(db)
        innings_id = match.current_innings_id
    with app.state.session_factory() as db:
        innings = db.get(Innings, innings_id)
        match = db.get(Match, match_id)
        assert innings is not None and match is not None
        market = db.scalar(
            select(PredictionMarket).where(
                PredictionMarket.match_id == match_id,
                PredictionMarket.innings_id == innings_id,
                PredictionMarket.over_number == 1,
            )
        )
        assert market is not None
        return match, innings, market


def _user(client: TestClient, *, name: str, email: str) -> tuple[str, str]:
    response = client.post(
        "/api/auth/register",
        json={"username": name, "email": email, "password": "StrongPass123"},
    )
    assert response.status_code == 201
    return response.json()["access_token"], response.json()["user"]["id"]


def _deliver(app, value: dict[str, object]):
    with app.state.session_factory() as db:
        return step_simulator(db, lambda _state: value)


@pytest.mark.parametrize(
    ("actual_runs", "expected"),
    [
        (4, [("exact", 10), ("adjacent", 3), ("non_adjacent", 0)]),
        (8, [("adjacent", 3), ("exact", 10), ("adjacent", 3)]),
        (14, [("non_adjacent", 0), ("adjacent", 3), ("exact", 10)]),
    ],
)
def test_prediction_bucket_scoring(actual_runs, expected) -> None:
    for bucket, result in zip(PredictionBucket, expected, strict=True):
        assert score_prediction(bucket, actual_runs) == result


def test_markets_open_lock_settle_extras_and_leaderboard(prediction_client) -> None:
    client, app = prediction_client
    match, innings, market = _prepare(app)
    assert market.status == "open"
    market_list = client.get(f"/api/matches/{match.slug}/predictions/markets").json()
    assert len(market_list) == 1
    assert market_list[0]["status"] == "open"
    assert market_list[0]["over_number"] == 1

    users = [
        _user(client, name="predict_exact", email="exact@example.com"),
        _user(client, name="predict_low", email="low@example.com"),
        _user(client, name="predict_high", email="high@example.com"),
    ]
    buckets = ["6-10", "0-5", "11+"]
    for (token, _user_id), bucket in zip(users, buckets, strict=True):
        response = client.post(
            f"/api/matches/{match.slug}/predictions",
            headers={"Authorization": f"Bearer {token}"},
            json={"innings_id": str(innings.id), "over_number": 1, "bucket": bucket},
        )
        assert response.status_code == 201
        assert response.json()["settlement_status"] == "pending"

    # A wide and no-ball add their complete totals; byes and leg-byes also
    # contribute to the innings change. Six legal deliveries, not eight raw
    # deliveries, complete this over.
    deliveries = [
        {"wide_runs": 2},
        {"is_no_ball": True, "completed_runs": 2},
        {"bye_runs": 1},
        {"leg_bye_runs": 2},
        {"batter_runs": 0},
        {"batter_runs": 0},
        {"batter_runs": 0},
        {"batter_runs": 0},
    ]
    first_ball = _deliver(app, deliveries[0])
    assert first_ball is not None
    with app.state.session_factory() as db:
        locked = db.scalar(select(PredictionMarket).where(PredictionMarket.id == market.id))
        assert locked is not None and locked.status == "locked"
    assert client.post(
        f"/api/matches/{match.slug}/predictions",
        headers={"Authorization": f"Bearer {users[0][0]}"},
        json={"innings_id": str(innings.id), "over_number": 1, "bucket": "0-5"},
    ).status_code == 409

    for delivery in deliveries[1:-1]:
        _deliver(app, delivery)
    with app.state.session_factory() as db:
        still_locked = db.get(PredictionMarket, market.id)
        assert still_locked is not None and still_locked.status == "locked"
    _deliver(app, deliveries[-1])
    with app.state.session_factory() as db:
        settled = db.scalar(select(PredictionMarket).where(PredictionMarket.id == market.id))
        rows = db.scalars(select(Prediction).where(Prediction.market_id == market.id).order_by(Prediction.bucket)).all()
        assert settled is not None
        assert settled.status == "settled"
        assert settled.actual_runs == 8
        assert [(row.bucket, row.awarded_points, row.result) for row in rows] == [
            ("0-5", 3, "adjacent"),
            ("11+", 3, "adjacent"),
            ("6-10", 10, "exact"),
        ]
        next_market = db.scalar(
            select(PredictionMarket).where(
                PredictionMarket.innings_id == innings.id,
                PredictionMarket.over_number == 2,
            )
        )
        assert next_market is not None and next_market.status == "open"

    settled_history = client.get(
        f"/api/matches/{match.slug}/predictions/me",
        headers={"Authorization": f"Bearer {users[0][0]}"},
    ).json()
    assert settled_history[0]["settlement_status"] == "settled"
    assert settled_history[0]["awarded_points"] == 10
    assert client.post(
        f"/api/matches/{match.slug}/predictions",
        headers={"Authorization": f"Bearer {users[0][0]}"},
        json={"innings_id": str(innings.id), "over_number": 1, "bucket": "0-5"},
    ).status_code == 409

    leaderboard = client.get("/api/leaderboard?limit=2&offset=0").json()
    assert [item["total_points"] for item in leaderboard["items"]] == [10, 3]
    assert leaderboard["items"][0]["username"] == "predict_exact"
    assert leaderboard["items"][0]["success_rate"] == 100
    assert leaderboard["items"][0]["exact_predictions"] == 1
    assert "email" not in leaderboard["items"][0]
    next_page = client.get("/api/leaderboard?limit=2&offset=2").json()
    assert len(next_page["items"]) == 1
    assert next_page["items"][0]["rank"] == 3
    assert next_page["items"][0]["username"] == "predict_low"


def test_prediction_validation_auth_duplicate_late_and_private_history(prediction_client) -> None:
    client, app = prediction_client
    match, innings, _ = _prepare(app)
    token, user_id = _user(client, name="single_picker", email="single@example.com")
    path = f"/api/matches/{match.id}/predictions"
    payload = {"innings_id": str(innings.id), "over_number": 1, "bucket": "0-5"}
    assert client.post(path, json=payload).status_code == 401
    assert client.post(path, headers={"Authorization": f"Bearer {token}"}, json={**payload, "bucket": "5-10"}).status_code == 422
    assert client.post(path, headers={"Authorization": f"Bearer {token}"}, json={**payload, "innings_id": str(UUID(int=0))}).status_code == 404
    assert client.post(path, headers={"Authorization": f"Bearer {token}"}, json={**payload, "over_number": 2}).status_code == 404
    assert client.post("/api/matches/missing/predictions", headers={"Authorization": f"Bearer {token}"}, json=payload).status_code == 404
    assert client.post(path, headers={"Authorization": f"Bearer {token}"}, json=payload).status_code == 201
    assert client.post(path, headers={"Authorization": f"Bearer {token}"}, json={**payload, "bucket": "6-10"}).status_code == 409

    history = client.get(
        f"/api/matches/{match.slug}/predictions/me",
        headers={"Authorization": f"Bearer {token}"},
    )
    assert history.status_code == 200
    assert len(history.json()) == 1
    assert history.json()[0]["bucket"] == "0-5"
    assert client.get(f"/api/matches/{match.slug}/predictions/me").status_code == 401


def test_hackathon_prediction_payload_alias_keeps_existing_contract(prediction_client) -> None:
    client, app = prediction_client
    match, innings, _market = _prepare(app)
    token, _ = _user(client, name="contract_predictor", email="contract-predictor@example.com")
    path = f"/api/matches/{match.slug}/predictions"
    headers = {"Authorization": f"Bearer {token}"}
    response = client.post(
        path,
        headers=headers,
        json={"innings": str(innings.id), "over": 1, "bucket": "0-5"},
    )
    assert response.status_code == 201
    assert response.json()["innings_id"] == str(innings.id)
    assert response.json()["over_number"] == 1
    assert client.post(
        path,
        headers=headers,
        json={"innings_id": str(innings.id), "over_number": 1, "bucket": "6-10"},
    ).status_code == 409
    assert client.post(path, headers=headers, json={"innings": str(innings.id), "over": 1, "bucket": "invalid"}).status_code == 422
    assert client.post(path, headers=headers, json={"innings": "not-a-uuid", "over": 1, "bucket": "0-5"}).status_code == 422
    assert client.post("/api/matches/missing/predictions", headers=headers, json={"innings": str(innings.id), "over": 1, "bucket": "0-5"}).status_code == 404


def test_match_leaderboard_filters_in_database_and_paginates(prediction_client) -> None:
    client, app = prediction_client
    demo, innings, _market = _prepare(app)
    first_token, first_id = _user(client, name="match_exact", email="match-exact@example.com")
    second_token, second_id = _user(client, name="match_adjacent", email="match-adjacent@example.com")
    for token, bucket, result, points in (
        (first_token, "6-10", "exact", 10),
        (second_token, "0-5", "adjacent", 3),
    ):
        created = client.post(
            f"/api/matches/{demo.slug}/predictions",
            headers={"Authorization": f"Bearer {token}"},
            json={"innings": str(innings.id), "over": 1, "bucket": bucket},
        )
        assert created.status_code == 201
        with app.state.session_factory() as db:
            prediction = db.get(Prediction, UUID(created.json()["id"]))
            assert prediction is not None
            prediction.settlement_status = "settled"
            prediction.result = result
            prediction.awarded_points = points
            db.commit()

    with app.state.session_factory() as db:
        other = Match(
            slug="other-match",
            home_team_id=demo.home_team_id,
            away_team_id=demo.away_team_id,
            status="completed",
            venue="Other ground",
            scheduled_start=datetime.now(timezone.utc),
        )
        db.add(other)
        db.flush()
        cycle = MatchCycle(match_id=other.id, cycle_number=1, status="completed")
        db.add(cycle)
        db.flush()
        other_innings = Innings(
            match_id=other.id,
            cycle_id=cycle.id,
            innings_number=1,
            batting_team_id=other.home_team_id,
            bowling_team_id=other.away_team_id,
            runs=0,
            wickets=0,
            legal_balls=0,
            overs_limit=20,
            status="completed",
            batting_order=[f"IND-BAT-{index:02d}" for index in range(1, 12)],
            bowler_ids=[f"AUS-BOWL-{index:02d}" for index in range(1, 6)],
        )
        db.add(other_innings)
        db.flush()
        unrelated_user = User(username="unrelated_winner", email="unrelated@example.com", hashed_password="unused")
        db.add(unrelated_user)
        db.flush()
        other_market = PredictionMarket(
            match_id=other.id,
            innings_id=other_innings.id,
            over_number=1,
            opening_total_runs=0,
            status="settled",
            actual_runs=12,
            settled_at=datetime.now(timezone.utc),
        )
        db.add(other_market)
        db.flush()
        db.add(Prediction(
            market_id=other_market.id,
            user_id=unrelated_user.id,
            match_id=other.id,
            innings_id=other_innings.id,
            over_number=1,
            bucket="11+",
            settlement_status="settled",
            result="exact",
            awarded_points=100,
        ))
        other_id = unrelated_user.id
        db.commit()

    first_page = client.get(f"/api/matches/{demo.slug}/leaderboard?limit=1&offset=0")
    assert first_page.status_code == 200
    assert [item["user_id"] for item in first_page.json()["items"]] == [first_id]
    assert first_page.json()["items"][0]["total_points"] == 10
    assert first_page.json()["items"][0]["exact_predictions"] == 1
    second_page = client.get(f"/api/matches/{demo.slug}/leaderboard?limit=1&offset=1")
    assert [item["user_id"] for item in second_page.json()["items"]] == [second_id]
    assert second_page.json()["items"][0]["rank"] == 2
    global_top = client.get("/api/leaderboard?limit=1&offset=0").json()["items"][0]
    assert global_top["user_id"] == str(other_id)
    assert client.get("/api/matches/missing/leaderboard").status_code == 404


def test_persisted_delivery_locks_a_stale_open_market(prediction_client) -> None:
    client, app = prediction_client
    match, innings, market = _prepare(app)
    token, _ = _user(client, name="late_picker", email="late@example.com")
    _deliver(app, {"batter_runs": 1})
    with app.state.session_factory() as db:
        stale = db.get(PredictionMarket, market.id)
        assert stale is not None
        stale.status = "open"
        stale.locked_at = None
        db.commit()
    response = client.post(
        f"/api/matches/{match.slug}/predictions",
        headers={"Authorization": f"Bearer {token}"},
        json={"innings_id": str(innings.id), "over_number": 1, "bucket": "0-5"},
    )
    assert response.status_code == 409
    with app.state.session_factory() as db:
        repaired = db.get(PredictionMarket, market.id)
        assert repaired is not None and repaired.status == "locked"
        assert repaired.locked_at is not None


def test_settlement_is_idempotent_and_rollback_is_recoverable(prediction_client) -> None:
    client, app = prediction_client
    match, innings, market = _prepare(app)
    token, user_id = _user(client, name="retry_picker", email="retry@example.com")
    response = client.post(
        f"/api/matches/{match.slug}/predictions",
        headers={"Authorization": f"Bearer {token}"},
        json={"innings_id": str(innings.id), "over_number": 1, "bucket": "0-5"},
    )
    assert response.status_code == 201
    _deliver(app, {"batter_runs": 4})

    with app.state.session_factory() as db:
        try:
            with db.begin():
                settle_over_market(db, match.id, innings.id, 1)
                raise RuntimeError("force rollback")
        except RuntimeError:
            pass
    with app.state.session_factory() as db:
        pending_market = db.get(PredictionMarket, market.id)
        pending_prediction = db.scalar(select(Prediction).where(Prediction.user_id == UUID(user_id)))
        assert pending_market is not None and pending_market.status == "locked"
        assert pending_prediction is not None and pending_prediction.settlement_status == "pending"

    with app.state.session_factory() as db:
        with db.begin():
            settle_over_market(db, match.id, innings.id, 1)
    with app.state.session_factory() as db:
        with db.begin():
            settled_once = settle_over_market(db, match.id, innings.id, 1)
            assert settled_once.status == "settled"
        prediction = db.scalar(select(Prediction).where(Prediction.user_id == UUID(user_id)))
        assert prediction is not None
        assert prediction.awarded_points == 10
        assert prediction.settlement_status == "settled"


def test_simulator_restart_keeps_market_lifecycle_and_partial_innings_settlement(prediction_client, monkeypatch) -> None:
    client, app = prediction_client
    import app.services.matches as match_service

    monkeypatch.setattr(match_service, "DEMO_OVERS_LIMIT", 1)
    match, innings, market = _prepare(app)
    token, _ = _user(client, name="restart_picker", email="restart@example.com")
    response = client.post(
        f"/api/matches/{match.slug}/predictions",
        headers={"Authorization": f"Bearer {token}"},
        json={"innings_id": str(innings.id), "over_number": 1, "bucket": "0-5"},
    )
    assert response.status_code == 201
    with app.state.session_factory() as db:
        prepare_demo_state(db)
    with app.state.session_factory() as db:
        same_market = db.get(PredictionMarket, market.id)
        assert same_market is not None and same_market.status == "open"

    for _ in range(6):
        _deliver(app, {"batter_runs": 1})
    with app.state.session_factory() as db:
        first = db.get(PredictionMarket, market.id)
        assert first is not None and first.status == "settled" and first.actual_runs == 6
    # Innings two is created on the following simulator transition and gets an
    # open market before its first delivery.
    with app.state.session_factory() as db:
        assert step_simulator(db) is None
        current = db.scalar(select(Match).where(Match.slug == "demo"))
        assert current is not None
        second_innings = db.get(Innings, current.current_innings_id)
        assert second_innings is not None and second_innings.innings_number == 2
        second_market = db.scalar(
            select(PredictionMarket).where(PredictionMarket.innings_id == second_innings.id)
        )
        assert second_market is not None and second_market.status == "open"
        second_innings.target = 1
        db.commit()
    _deliver(app, {"batter_runs": 1})
    with app.state.session_factory() as db:
        completed_market = db.get(PredictionMarket, second_market.id)
        assert completed_market is not None
        assert completed_market.status == "settled"
        assert completed_market.actual_runs == 1
    with app.state.session_factory() as db:
        assert step_simulator(db) is None
        completed_match = db.scalar(select(Match).where(Match.slug == "demo"))
        assert completed_match is not None and completed_match.status == "completed"
        open_markets = db.scalars(
            select(PredictionMarket).where(
                PredictionMarket.innings_id == second_market.innings_id,
                PredictionMarket.status == "open",
            )
        ).all()
        assert open_markets == []
