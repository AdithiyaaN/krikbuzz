from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from threading import Event
from uuid import UUID

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, func, select

from app.core.config import Settings
from app.main import create_app
from app.models.ai import Commentary
from app.models.base import Base
from app.models.chat import ChatMessage
from app.models.match import Ball, Innings, Match, MatchCycle
from app.models.prediction import Prediction, PredictionMarket
from app.models.user import User
from app.services.retention import CompletedCycleRetentionWorker, delete_old_completed_cycle_batch
from app.services.simulator import initialize_demo_match, step_simulator


@pytest.fixture
def retention_client() -> Iterator[tuple[TestClient, object]]:
    settings = Settings(
        app_env="test",
        app_name="Retention Test API",
        database_url="sqlite+pysqlite:///:memory:",
        api_prefix="/api",
        jwt_secret_key="retention-test-secret-long-enough-for-hs256-signing",
        jwt_algorithm="HS256",
        access_token_expire_minutes=15,
        admin_email="admin@example.com",
    )
    app = create_app(settings)
    with TestClient(app) as client:
        Base.metadata.create_all(app.state.engine)
        with app.state.engine.connect() as connection:
            connection.exec_driver_sql("PRAGMA foreign_keys=ON")
            assert connection.exec_driver_sql("PRAGMA foreign_keys").scalar_one() == 1
        yield client, app


def _seed_retention_fixture(app) -> tuple[UUID, list[UUID], UUID, UUID]:
    with app.state.session_factory() as db:
        match = initialize_demo_match(db)
        match_id = match.id
        home_team_id = match.home_team_id
        away_team_id = match.away_team_id
        user = User(
            username="retentionfan",
            email="retentionfan@example.com",
            hashed_password="isolated-test-hash",
        )
        db.add(user)
        db.flush()
        user_id = user.id
        started = datetime.now(timezone.utc) - timedelta(days=30)
        completed_ids: list[UUID] = []
        oldest_first_innings_id: UUID | None = None
        oldest_ball_id: UUID | None = None
        oldest_market_id: UUID | None = None

        for cycle_number in range(1, 17):
            completed_at = started + timedelta(hours=cycle_number)
            cycle = MatchCycle(
                match_id=match_id,
                cycle_number=cycle_number,
                status="completed",
                result=f"Home team won by {cycle_number} runs",
                started_at=completed_at - timedelta(hours=3),
                completed_at=completed_at,
            )
            db.add(cycle)
            db.flush()
            completed_ids.append(cycle.id)
            first_innings = Innings(
                match_id=match_id,
                cycle_id=cycle.id,
                innings_number=1,
                batting_team_id=home_team_id,
                bowling_team_id=away_team_id,
                runs=0,
                wickets=0,
                legal_balls=0,
                overs_limit=20,
                status="in_progress",
                batting_order=[f"IND-BAT-{number:02d}" for number in range(1, 12)],
                bowler_ids=[f"AUS-BOWL-{number:02d}" for number in range(1, 6)],
            )
            second_innings = Innings(
                match_id=match_id,
                cycle_id=cycle.id,
                innings_number=2,
                batting_team_id=away_team_id,
                bowling_team_id=home_team_id,
                runs=0,
                wickets=0,
                legal_balls=0,
                overs_limit=20,
                target=1,
                status="in_progress",
                batting_order=[f"AUS-BAT-{number:02d}" for number in range(1, 12)],
                bowler_ids=[f"IND-BOWL-{number:02d}" for number in range(1, 6)],
            )
            db.add_all([first_innings, second_innings])
            db.flush()
            if cycle_number == 1:
                oldest_first_innings_id = first_innings.id
                ball = Ball(
                    match_id=match_id,
                    innings_id=first_innings.id,
                    seq=1,
                    over_number=1,
                    ball_number=1,
                    striker_id="IND-BAT-01",
                    non_striker_id="IND-BAT-02",
                    bowler_id="AUS-BOWL-01",
                    batter_runs=0,
                    total_runs=0,
                    is_legal=True,
                )
                db.add(ball)
                db.flush()
                oldest_ball_id = ball.id
                db.add(
                    Commentary(
                        match_id=match_id,
                        ball_id=ball.id,
                        commentary_type="delivery",
                        commentary_seq=1,
                        content="Oldest cycle delivery",
                        provider="test",
                        model="test",
                        generation_status="completed",
                    )
                )
                market = PredictionMarket(
                    match_id=match_id,
                    innings_id=first_innings.id,
                    over_number=1,
                    opening_total_runs=0,
                    status="open",
                )
                db.add(market)
                db.flush()
                oldest_market_id = market.id
                db.add(
                    Prediction(
                        market_id=market.id,
                        user_id=user_id,
                        match_id=match_id,
                        innings_id=first_innings.id,
                        over_number=1,
                        bucket="0-5",
                    )
                )

        active_cycle = MatchCycle(match_id=match_id, cycle_number=17, status="running")
        unfinished_cycle = MatchCycle(match_id=match_id, cycle_number=18, status="running")
        db.add_all([active_cycle, unfinished_cycle])
        db.flush()
        active_innings = Innings(
            match_id=match_id,
            cycle_id=active_cycle.id,
            innings_number=1,
            batting_team_id=home_team_id,
            bowling_team_id=away_team_id,
            runs=0,
            wickets=0,
            legal_balls=0,
            overs_limit=20,
            status="in_progress",
            batting_order=[f"IND-BAT-{number:02d}" for number in range(1, 12)],
            bowler_ids=[f"AUS-BOWL-{number:02d}" for number in range(1, 6)],
        )
        unfinished_innings = Innings(
            match_id=match_id,
            cycle_id=unfinished_cycle.id,
            innings_number=1,
            batting_team_id=home_team_id,
            bowling_team_id=away_team_id,
            runs=0,
            wickets=0,
            legal_balls=0,
            overs_limit=20,
            status="in_progress",
            batting_order=[f"IND-BAT-{number:02d}" for number in range(1, 12)],
            bowler_ids=[f"AUS-BOWL-{number:02d}" for number in range(1, 6)],
        )
        db.add_all([active_innings, unfinished_innings])
        db.flush()
        match.current_innings_id = active_innings.id
        match.status = "live"
        db.add(
            ChatMessage(
                match_id=match_id,
                user_id=user_id,
                chat_seq=1,
                content="Match scoped message stays",
                moderation_status="approved",
            )
        )

        unrelated = Match(
            slug="unrelated-fixture",
            home_team_id=home_team_id,
            away_team_id=away_team_id,
            status="completed",
            venue="Separate ground",
            scheduled_start=started,
        )
        db.add(unrelated)
        db.flush()
        unrelated_cycle = MatchCycle(match_id=unrelated.id, cycle_number=1, status="completed", completed_at=started)
        db.add(unrelated_cycle)
        db.commit()
        return match_id, completed_ids, active_cycle.id, unfinished_cycle.id


def test_retention_keeps_latest_15_and_cascades_only_cycle_data(retention_client) -> None:
    client, app = retention_client
    match_id, completed_ids, active_cycle_id, unfinished_cycle_id = _seed_retention_fixture(app)
    with app.state.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(Ball)) == 1
        assert db.scalar(select(func.count()).select_from(Commentary)) == 1
        assert db.scalar(select(func.count()).select_from(PredictionMarket)) == 1
        assert db.scalar(select(func.count()).select_from(Prediction)) == 1

    deleted = delete_old_completed_cycle_batch(app.state.session_factory, match_id)
    assert deleted == 1
    assert delete_old_completed_cycle_batch(app.state.session_factory, match_id) == 0

    with app.state.session_factory() as db:
        retained = db.scalars(
            select(MatchCycle)
            .where(MatchCycle.match_id == match_id, MatchCycle.status == "completed")
            .order_by(MatchCycle.cycle_number.asc())
        ).all()
        assert [cycle.id for cycle in retained] == completed_ids[1:]
        assert db.get(MatchCycle, active_cycle_id) is not None
        assert db.get(MatchCycle, unfinished_cycle_id) is not None
        assert db.scalar(select(func.count()).select_from(Ball)) == 0
        assert db.scalar(select(func.count()).select_from(Commentary)) == 0
        assert db.scalar(select(func.count()).select_from(PredictionMarket)) == 0
        assert db.scalar(select(func.count()).select_from(Prediction)) == 0
        assert db.scalar(select(func.count()).select_from(ChatMessage)) == 1
        assert db.scalar(select(func.count()).select_from(User)) == 1
        unrelated = db.scalar(select(Match).where(Match.slug == "unrelated-fixture"))
        assert unrelated is not None
        assert db.scalar(select(func.count()).select_from(MatchCycle).where(MatchCycle.match_id == unrelated.id)) == 1

    history = client.get("/api/matches/cycles/completed?limit=100").json()
    assert len(history["cycles"]) == 15
    assert history["total"] == 15
    assert history["has_more"] is False
    assert [cycle["id"] for cycle in history["cycles"]] == [str(cycle_id) for cycle_id in reversed(completed_ids[1:])]
    for cycle_id in completed_ids[1:]:
        response = client.get(f"/api/matches/{match_id}?cycle_id={cycle_id}")
        assert response.status_code == 200
        assert response.json()["cycle"]["id"] == str(cycle_id)


def test_retention_worker_does_not_block_simulator_delivery(retention_client, monkeypatch) -> None:
    _, app = retention_client
    match_id, _completed_ids, _active_cycle_id, _unfinished_cycle_id = _seed_retention_fixture(app)
    cleanup_entered = Event()
    release_cleanup = Event()
    from app.services import retention

    real_cleanup = retention.delete_old_completed_cycle_batch

    def delayed_cleanup(*args, **kwargs):
        cleanup_entered.set()
        assert release_cleanup.wait(5)
        return real_cleanup(*args, **kwargs)

    monkeypatch.setattr(retention, "delete_old_completed_cycle_batch", delayed_cleanup)
    worker = CompletedCycleRetentionWorker(app.state.session_factory, match_id)
    worker.start()
    try:
        worker.request_cleanup()
        assert cleanup_entered.wait(5)
        with app.state.session_factory() as db:
            active_match = db.get(Match, match_id)
            assert active_match is not None
            active_match.status = "live"
            db.commit()
        with app.state.session_factory() as db:
            ball = step_simulator(db, lambda _state: {"batter_runs": 0})
        assert ball is not None
    finally:
        release_cleanup.set()
        worker.stop()
