from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import Sequence, func, select, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session

from app.cricket import (
    DeliveryInput,
    DismissalType,
    MatchState,
    WicketInput,
    process_delivery,
    set_current_bowler,
)
from app.models.match import Ball, Innings, Match, MatchCycle, Team
from app.services.predictions import ensure_market_for_over

DEMO_SLUG = "demo"
DEMO_OVERS_LIMIT = 20


def ball_sequence_name(match_id: UUID) -> str:
    return f"krikbuzz_ball_seq_{match_id.hex}"


def ensure_ball_sequence(engine: Engine, match_id: UUID, start: int = 1) -> None:
    if engine.dialect.name != "postgresql":
        return
    Sequence(ball_sequence_name(match_id), start=start).create(bind=engine, checkfirst=True)


def allocate_ball_sequence(db: Session, match_id: UUID) -> int:
    if db.get_bind().dialect.name == "postgresql":
        # nextval is deliberately non-transactional; this xact lock serializes
        # each match's sequence allocation and delivery commit ordering.
        db.execute(
            text("SELECT pg_advisory_xact_lock(hashtextextended(:match_id, 0))"),
            {"match_id": str(match_id)},
        )
        sequence = Sequence(ball_sequence_name(match_id))
        return int(db.scalar(select(sequence.next_value())))

    # SQLite is used for isolated functional tests only. PostgreSQL's sequence
    # and advisory-lock path provides production rollback/concurrency semantics.
    current = db.scalar(select(func.max(Ball.seq)).where(Ball.match_id == match_id))
    return int(current or 0) + 1


def _get_or_create_team(db: Session, *, name: str, short_name: str) -> Team:
    team = db.scalar(select(Team).where(Team.short_name == short_name))
    if team is None:
        team = Team(name=name, short_name=short_name)
        db.add(team)
        db.flush()
    return team


def initialize_demo_match(db: Session) -> Match:
    """Create the demo fixture once, without modifying existing history."""
    home = _get_or_create_team(db, name="India", short_name="IND")
    away = _get_or_create_team(db, name="Australia", short_name="AUS")
    match = db.scalar(select(Match).where(Match.slug == DEMO_SLUG))
    if match is None:
        match = Match(
            slug=DEMO_SLUG,
            home_team_id=home.id,
            away_team_id=away.id,
            status="scheduled",
            venue="Melbourne Cricket Ground",
            scheduled_start=datetime.now(timezone.utc),
        )
        db.add(match)
        db.commit()
        db.refresh(match)
    else:
        db.commit()

    if db.get_bind().dialect.name == "postgresql":
        highest = db.scalar(select(func.max(Ball.seq)).where(Ball.match_id == match.id)) or 0
        ensure_ball_sequence(db.get_bind(), match.id, int(highest) + 1)
    return match


def _team_batter_ids(short_name: str) -> list[str]:
    return [f"{short_name}-BAT-{number:02d}" for number in range(1, 12)]


def _team_bowler_ids(short_name: str) -> list[str]:
    return [f"{short_name}-BOWL-{number:02d}" for number in range(1, 6)]


def _create_innings(
    db: Session,
    *,
    match: Match,
    cycle: MatchCycle,
    innings_number: int,
    batting_team_id: UUID,
    bowling_team_id: UUID,
    target: int | None,
) -> Innings:
    batting_team = db.get(Team, batting_team_id)
    bowling_team = db.get(Team, bowling_team_id)
    if batting_team is None or bowling_team is None:
        raise ValueError("Match team disappeared while creating innings")
    innings = Innings(
        match_id=match.id,
        cycle_id=cycle.id,
        innings_number=innings_number,
        batting_team_id=batting_team_id,
        bowling_team_id=bowling_team_id,
        runs=0,
        wickets=0,
        legal_balls=0,
        overs_limit=DEMO_OVERS_LIMIT,
        target=target,
        status="in_progress",
        batting_order=_team_batter_ids(batting_team.short_name),
        bowler_ids=_team_bowler_ids(bowling_team.short_name),
    )
    db.add(innings)
    db.flush()
    match.current_innings_id = innings.id
    match.status = "live"
    ensure_market_for_over(db, match, innings, over_number=1)
    return innings


def _create_cycle(db: Session, match: Match, cycle_number: int) -> Innings:
    cycle = MatchCycle(match_id=match.id, cycle_number=cycle_number, status="running")
    db.add(cycle)
    db.flush()
    return _create_innings(
        db,
        match=match,
        cycle=cycle,
        innings_number=1,
        batting_team_id=match.home_team_id,
        bowling_team_id=match.away_team_id,
        target=None,
    )


def ensure_current_innings(db: Session, match: Match) -> Innings:
    if match.current_innings_id is not None:
        innings = db.get(Innings, match.current_innings_id)
        if innings is not None:
            return innings
        raise ValueError("Match current innings reference is invalid")
    latest_cycle_number = db.scalar(
        select(func.max(MatchCycle.cycle_number)).where(MatchCycle.match_id == match.id)
    ) or 0
    return _create_cycle(db, match, int(latest_cycle_number) + 1)


def build_initial_state(innings: Innings, match: Match) -> MatchState:
    return MatchState(
        match_id=str(match.id),
        innings_number=innings.innings_number,
        batting_team_id=str(innings.batting_team_id),
        bowling_team_id=str(innings.bowling_team_id),
        batting_order=tuple(innings.batting_order),
        bowler_ids=tuple(innings.bowler_ids),
        striker_id=innings.batting_order[0],
        non_striker_id=innings.batting_order[1],
        current_bowler_id=innings.bowler_ids[0],
        overs_limit=innings.overs_limit,
        target_runs=innings.target,
    )


def restore_innings_state(db: Session, match: Match, innings: Innings) -> MatchState:
    state = build_initial_state(innings, match)
    balls = db.scalars(
        select(Ball).where(Ball.innings_id == innings.id).order_by(Ball.seq.asc())
    ).all()
    for ball in balls:
        if state.current_bowler_id != ball.bowler_id:
            state = set_current_bowler(state, ball.bowler_id)
        if (ball.striker_id, ball.non_striker_id) != (state.striker_id, state.non_striker_id):
            raise ValueError("Persisted batter ends do not match delivery replay state")
        if (ball.over_number, ball.ball_number) != (state.current_over, state.ball_in_current_over + 1):
            raise ValueError("Persisted over/ball location does not match delivery replay state")
        wicket = None
        if ball.wicket_type is not None:
            if ball.dismissed_batter_id is None:
                raise ValueError("Persisted wicket is missing dismissed batter")
            wicket = WicketInput(
                dismissal=DismissalType(ball.wicket_type),
                dismissed_batter_id=ball.dismissed_batter_id,
            )
        delivery = DeliveryInput(
            batter_runs=ball.batter_runs,
            wide_runs=ball.wide_runs,
            is_no_ball=ball.is_no_ball,
            no_ball_runs=ball.no_ball_runs if ball.is_no_ball else None,
            completed_runs=ball.completed_runs,
            bye_runs=ball.bye_runs,
            leg_bye_runs=ball.leg_bye_runs,
            wicket=wicket,
        )
        if ball.is_legal != delivery.is_legal or ball.total_runs != delivery.total_runs:
            raise ValueError("Persisted delivery summary does not match its input")
        state = process_delivery(state, delivery).state
    if (state.total_runs, state.wickets, state.legal_balls, state.status.value) != (
        innings.runs,
        innings.wickets,
        innings.legal_balls,
        innings.status,
    ):
        raise ValueError("Persisted innings summary does not match its delivery history")
    return state
