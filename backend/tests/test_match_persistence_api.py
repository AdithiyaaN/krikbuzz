from collections.abc import Iterator
from datetime import datetime, timezone

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.core.config import Settings
from app.main import create_app
from app.models.base import Base
from app.models.match import Ball, Innings, Match, MatchCycle, Team
from app.services.users import bootstrap_admin
from app.services.matches import initialize_demo_match
from app.services.simulator import step_simulator


@pytest.fixture
def match_client() -> Iterator[tuple[TestClient, object]]:
    settings = Settings(
        app_env="test",
        app_name="Match Test API",
        database_url="sqlite+pysqlite:///:memory:",
        api_prefix="/api",
        jwt_secret_key="match-test-secret-long-enough-for-hs256-signing",
        jwt_algorithm="HS256",
        access_token_expire_minutes=15,
        admin_email="admin@example.com",
    )
    app = create_app(settings)
    with TestClient(app) as client:
        Base.metadata.create_all(app.state.engine)
        yield client, app


def _init_demo(app) -> Match:
    with app.state.session_factory() as db:
        match = initialize_demo_match(db)
        match_id = match.id
    with app.state.session_factory() as db:
        return db.get(Match, match_id)


def _deliver(app, delivery_factory=None, bowler_factory=None):
    with app.state.session_factory() as db:
        return step_simulator(db, delivery_factory, bowler_factory)


def test_demo_initialization_is_idempotent(match_client) -> None:
    _, app = match_client
    first = _init_demo(app)
    second = _init_demo(app)
    assert first.id == second.id
    assert first.slug == "demo"
    with app.state.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(Team)) == 2
        assert db.scalar(select(func.count()).select_from(Match)) == 1
        assert db.scalar(select(func.count()).select_from(Innings)) == 0


def test_delivery_persists_and_updates_innings_transactionally(match_client) -> None:
    _, app = match_client
    _init_demo(app)
    ball = _deliver(app, lambda _state: {"batter_runs": 4})
    assert ball is not None
    assert ball.seq == 1
    assert ball.total_runs == 4
    with app.state.session_factory() as db:
        innings = db.get(Innings, ball.innings_id)
        assert innings is not None
        assert (innings.runs, innings.wickets, innings.legal_balls) == (4, 0, 1)
        assert ball.extras == {"wide": 0, "no_ball": 0, "bye": 0, "leg_bye": 0}


def test_simulator_selects_new_bowler_at_over_boundary(match_client) -> None:
    _, app = match_client
    _init_demo(app)
    for _ in range(6):
        _deliver(app, lambda _state: {"batter_runs": 0})
    ball = _deliver(
        app,
        lambda _state: {"batter_runs": 0},
        bowler_factory=lambda _state: "AUS-BOWL-02",
    )
    assert ball is not None
    assert ball.bowler_id == "AUS-BOWL-02"


def test_duplicate_match_sequence_is_rejected_by_database(match_client) -> None:
    _, app = match_client
    _init_demo(app)
    ball = _deliver(app, lambda _state: {"batter_runs": 1})
    assert ball is not None
    with app.state.session_factory() as db:
        duplicate = Ball(
            match_id=ball.match_id,
            innings_id=ball.innings_id,
            seq=ball.seq,
            over_number=ball.over_number,
            ball_number=ball.ball_number,
            striker_id=ball.striker_id,
            non_striker_id=ball.non_striker_id,
            bowler_id=ball.bowler_id,
            batter_runs=ball.batter_runs,
            wide_runs=ball.wide_runs,
            is_no_ball=ball.is_no_ball,
            no_ball_runs=ball.no_ball_runs,
            completed_runs=ball.completed_runs,
            bye_runs=ball.bye_runs,
            leg_bye_runs=ball.leg_bye_runs,
            extras=ball.extras,
            total_runs=ball.total_runs,
            wicket_type=ball.wicket_type,
            dismissed_batter_id=ball.dismissed_batter_id,
            is_legal=ball.is_legal,
        )
        db.add(duplicate)
        with pytest.raises(IntegrityError):
            db.commit()


def test_match_list_detail_and_ball_replay_pagination(match_client) -> None:
    client, app = match_client
    match = _init_demo(app)
    for runs in (0, 1, 2, 4, 6):
        _deliver(app, lambda _state, scored=runs: {"batter_runs": scored})

    listing = client.get("/api/matches")
    assert listing.status_code == 200
    assert listing.json()[0]["slug"] == "demo"
    assert listing.json()[0]["current_score"]["runs"] == 13

    detail = client.get("/api/matches/demo")
    assert detail.status_code == 200
    assert detail.json()["id"] == str(match.id)
    assert detail.json()["current_innings"]["overs"] == "0.5"
    assert detail.json()["current_innings"]["runs"] == 13
    by_uuid = client.get(f"/api/matches/{match.id}")
    assert by_uuid.status_code == 200

    first_page = client.get("/api/matches/demo/balls?since=0&limit=2")
    assert first_page.status_code == 200
    body = first_page.json()
    assert [ball["seq"] for ball in body["balls"]] == [1, 2]
    assert body["latest_seq"] == 5
    assert body["has_more"] is True
    assert body["next_since"] == 2

    second_page = client.get("/api/matches/demo/balls?since=2&limit=2").json()
    assert [ball["seq"] for ball in second_page["balls"]] == [3, 4]
    last_page = client.get("/api/matches/demo/balls?since=4&limit=2").json()
    assert [ball["seq"] for ball in last_page["balls"]] == [5]
    assert last_page["has_more"] is False


def test_unhandled_match_error_keeps_allowed_origin_cors_header(monkeypatch) -> None:
    origin = "https://krikbuzz-live-lilac-three.vercel.app"
    settings = Settings(
        app_env="test",
        app_name="Match Test API",
        database_url="sqlite+pysqlite:///:memory:",
        api_prefix="/api",
        jwt_secret_key="match-test-secret-long-enough-for-hs256-signing",
        jwt_algorithm="HS256",
        access_token_expire_minutes=15,
        admin_email="admin@example.com",
        allowed_origins=[origin],
    )
    app = create_app(settings)

    def fail_lookup(*_args):
        raise RuntimeError("injected failure")

    monkeypatch.setattr("app.api.routes.matches._lookup_match", fail_lookup)
    with TestClient(app, raise_server_exceptions=False) as client:
        Base.metadata.create_all(app.state.engine)
        response = client.get("/api/matches/demo", headers={"Origin": origin})
    assert response.status_code == 500
    assert response.headers["access-control-allow-origin"] == origin
    assert response.json() == {"detail": "Internal server error"}


def test_api_exposes_authoritative_batter_status_and_dismissal(match_client) -> None:
    client, app = match_client
    _init_demo(app)
    first = _deliver(app, lambda _state: {"batter_runs": 1})
    assert first is not None
    with app.state.session_factory() as db:
        innings = db.get(Innings, first.innings_id)
        assert innings is not None
        assert innings.batting_order[0] == "IND-BAT-01"
        assert innings.batting_order[1] == "IND-BAT-02"

    detail = client.get("/api/matches/demo").json()
    batters = detail["current_innings"]["batters"]
    assert batters["IND-BAT-02"]["status"] == "striker"
    assert batters["IND-BAT-01"]["status"] == "non_striker"
    assert batters["IND-BAT-03"]["status"] == "yet_to_bat"

    _deliver(
        app,
        lambda _state: {
            "wicket": {"dismissal": "caught", "dismissed_batter_id": "IND-BAT-02"}
        },
    )
    detail = client.get("/api/matches/demo").json()
    batters = detail["current_innings"]["batters"]
    assert batters["IND-BAT-03"]["status"] == "striker"
    assert batters["IND-BAT-01"]["status"] == "non_striker"
    assert batters["IND-BAT-02"]["status"] == "dismissed"
    assert batters["IND-BAT-02"]["dismissal_type"] == "caught"
    assert batters["IND-BAT-04"]["status"] == "yet_to_bat"


def test_replay_since_filters_and_unknown_match_returns_404(match_client) -> None:
    client, app = match_client
    _init_demo(app)
    for _ in range(3):
        _deliver(app, lambda _state: {"batter_runs": 1})
    response = client.get("/api/matches/demo/balls?since=1")
    assert [ball["seq"] for ball in response.json()["balls"]] == [2, 3]
    assert client.get("/api/matches/missing").status_code == 404
    assert client.get("/api/matches/missing/balls").status_code == 404
    assert client.get("/api/matches/demo/balls?since=-1").status_code == 422


def test_simulator_recovery_replays_persisted_deliveries(match_client) -> None:
    _, app = match_client
    _init_demo(app)
    _deliver(app, lambda _state: {"batter_runs": 4})
    _deliver(app, lambda _state: {"wide_runs": 2})
    with app.state.session_factory() as db:
        match = db.scalar(select(Match).where(Match.slug == "demo"))
        innings = db.get(Innings, match.current_innings_id)
        from app.services.matches import restore_innings_state

        restored = restore_innings_state(db, match, innings)
    assert restored.total_runs == 6
    assert restored.legal_balls == 1
    assert restored.striker_id == "IND-BAT-02"


def test_sequence_remains_monotonic_across_innings_and_cycles(match_client, monkeypatch) -> None:
    client, app = match_client
    _init_demo(app)
    import app.services.matches as match_service

    monkeypatch.setattr(match_service, "DEMO_OVERS_LIMIT", 1)
    seqs: list[int] = []
    for _ in range(6):
        ball = _deliver(app, lambda _state: {"batter_runs": 0})
        seqs.append(ball.seq)
    # First innings completes; this call advances to innings two without a ball.
    assert _deliver(app, lambda _state: {"batter_runs": 0}) is None
    second_innings = client.get("/api/matches/demo").json()
    assert second_innings["cycle"]["cycle_number"] == 1
    assert len(second_innings["cycle"]["innings"]) == 2
    assert second_innings["current_innings"]["innings_number"] == 2
    assert second_innings["current_innings"]["target"] == 1
    for _ in range(6):
        ball = _deliver(app, lambda _state: {"batter_runs": 0})
        seqs.append(ball.seq)
    # Completion is persisted, then the following step starts the next cycle.
    assert _deliver(app, lambda _state: {"batter_runs": 0}) is None
    completed = client.get("/api/matches/demo").json()
    assert completed["status"] == "completed"
    assert completed["cycle"]["status"] == "completed"
    assert completed["cycle"]["completed_at"] is not None
    assert len(completed["cycle"]["innings"]) == 2
    history_page = client.get("/api/matches/cycles/completed?limit=1&offset=0").json()
    assert history_page["total"] == 1
    assert history_page["has_more"] is False
    historical_cycle = history_page["cycles"][0]
    assert historical_cycle["id"] == completed["cycle"]["id"]
    assert historical_cycle["result"] == completed["cycle"]["result"]
    assert [innings["runs"] for innings in historical_cycle["innings"]] == [0, 0]
    historical_scorecard = client.get(
        f"/api/matches/demo?cycle_id={historical_cycle['id']}"
    ).json()
    assert historical_scorecard["status"] == "completed"
    assert historical_scorecard["cycle"]["id"] == historical_cycle["id"]
    historical_scores = [innings["runs"] for innings in historical_scorecard["cycle"]["innings"]]
    assert _deliver(app, lambda _state: {"batter_runs": 0}) is None
    new_cycle = client.get("/api/matches/demo").json()
    assert new_cycle["status"] == "live"
    assert client.get("/api/matches").json()[0]["status"] == "live"
    assert new_cycle["cycle"]["cycle_number"] == 2
    assert new_cycle["cycle"]["id"] != completed["cycle"]["id"]
    assert len(new_cycle["cycle"]["innings"]) == 1
    assert new_cycle["status"] == "live"
    preserved = client.get(
        f"/api/matches/demo?cycle_id={historical_cycle['id']}"
    ).json()
    assert [innings["runs"] for innings in preserved["cycle"]["innings"]] == historical_scores
    assert client.get("/api/matches/cycles/completed?limit=1&offset=0").json()["cycles"][0]["id"] == historical_cycle["id"]
    next_cycle_ball = _deliver(app, lambda _state: {"batter_runs": 0})
    assert next_cycle_ball is not None
    seqs.append(next_cycle_ball.seq)
    preserved_after_new_delivery = client.get(
        f"/api/matches/demo?cycle_id={historical_cycle['id']}"
    ).json()
    assert [innings["runs"] for innings in preserved_after_new_delivery["cycle"]["innings"]] == historical_scores
    assert client.get("/api/matches/cycles/completed?limit=1&offset=0").json()["cycles"][0]["id"] == historical_cycle["id"]
    assert seqs == list(range(1, 14))
    with app.state.session_factory() as db:
        assert db.scalar(select(func.count()).select_from(MatchCycle)) == 2
        cycles = db.scalars(select(MatchCycle).order_by(MatchCycle.cycle_number.asc())).all()
        assert cycles[0].status == "completed"
        assert cycles[0].result
        assert cycles[1].status == "running"
        match = db.scalar(select(Match).where(Match.slug == "demo"))
        assert match.status == "live"


def test_admin_simulator_start_requires_admin_and_launches_separate_process(match_client, monkeypatch) -> None:
    client, app = match_client
    regular = client.post(
        "/api/auth/register",
        json={"username": "regular_user", "email": "regular@example.com", "password": "StrongPass123"},
    ).json()
    regular_response = client.post(
        "/api/admin/simulator/start",
        headers={"Authorization": f"Bearer {regular['access_token']}"},
    )
    assert regular_response.status_code == 403

    admin_registration = client.post(
        "/api/auth/register",
        json={"username": "demo_admin", "email": "admin@example.com", "password": "StrongPass123"},
    )
    assert admin_registration.status_code == 201
    with app.state.session_factory() as db:
        bootstrap_admin(db, str(app.state.settings.admin_email))
    admin_token = client.post(
        "/api/auth/login",
        json={"email": "admin@example.com", "password": "StrongPass123"},
    ).json()["access_token"]

    launched: list[tuple[object, dict[str, object]]] = []

    def fake_popen(command, **kwargs):
        launched.append((command, kwargs))

    monkeypatch.setattr("app.api.routes.admin.subprocess.Popen", fake_popen)
    response = client.post(
        "/api/admin/simulator/start",
        headers={"Authorization": f"Bearer {admin_token}"},
    )
    assert response.status_code == 202
    assert response.json() == {"status": "start_requested"}
    assert launched[0][0][1:4] == ["-m", "app.simulator", "run"]


def test_match_scoped_simulator_contract_is_admin_only_and_deduplicates(match_client, monkeypatch) -> None:
    client, app = match_client
    demo = _init_demo(app)
    assert client.post(f"/api/matches/{demo.slug}/simulate").status_code == 401

    regular = client.post(
        "/api/auth/register",
        json={"username": "simulate_fan", "email": "simulate-fan@example.com", "password": "StrongPass123"},
    ).json()
    regular_headers = {"Authorization": f"Bearer {regular['access_token']}"}
    assert client.post(f"/api/matches/{demo.slug}/simulate", headers=regular_headers).status_code == 403

    admin = client.post(
        "/api/auth/register",
        json={"username": "simulate_admin", "email": "admin@example.com", "password": "StrongPass123"},
    ).json()
    with app.state.session_factory() as db:
        bootstrap_admin(db, str(app.state.settings.admin_email))
        other = Match(
            slug="not-simulated",
            home_team_id=demo.home_team_id,
            away_team_id=demo.away_team_id,
            status="scheduled",
            venue="Another ground",
            scheduled_start=datetime.now(timezone.utc),
        )
        db.add(other)
        db.commit()
        other_id = other.id
    admin_headers = {"Authorization": f"Bearer {admin['access_token']}"}
    assert client.post("/api/matches/missing/simulate", headers=admin_headers).status_code == 404
    assert client.post(f"/api/matches/{other_id}/simulate", headers=admin_headers).status_code == 409

    launches: list[object] = []
    monkeypatch.setattr("app.api.routes.admin.simulator_controller_active", lambda _engine: False)
    monkeypatch.setattr("app.api.routes.admin.subprocess.Popen", lambda command, **_kwargs: launches.append(command))
    started = client.post(f"/api/matches/{demo.id}/simulate", headers=admin_headers)
    assert started.status_code == 202
    assert started.json() == {"status": "start_requested"}
    assert len(launches) == 1

    monkeypatch.setattr("app.api.routes.admin.simulator_controller_active", lambda _engine: True)
    already_running = client.post(f"/api/matches/{demo.slug}/simulate", headers=admin_headers)
    assert already_running.status_code == 202
    assert already_running.json() == {"status": "already_running"}
    assert len(launches) == 1
