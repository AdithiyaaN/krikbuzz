import logging
import random
from datetime import datetime, timezone
from typing import Callable
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.cricket import (
    DeliveryInput,
    DismissalType,
    InningsStatus,
    MatchState,
    WicketInput,
    process_delivery,
    set_current_bowler,
)
from app.models.match import Ball, Innings, Match, MatchCycle, Team
from app.services.matches import (
    DEMO_SLUG,
    _create_cycle,
    _create_innings,
    allocate_ball_sequence,
    ensure_current_innings,
    initialize_demo_match,
    restore_innings_state,
)
from app.services.predictions import ensure_market_for_over, lock_market_for_delivery, settle_over_market

logger = logging.getLogger(__name__)
DEFAULT_DELIVERY_INTERVAL_SECONDS = 2.5


def generate_delivery(state: MatchState, rng: random.Random) -> DeliveryInput:
    roll = rng.random()
    if roll < 0.055:
        return DeliveryInput(wide_runs=1 if rng.random() < 0.85 else 2)
    if roll < 0.09:
        wicket = None
        if rng.random() < 0.025:
            wicket = WicketInput(
                dismissal=DismissalType.RUN_OUT,
                dismissed_batter_id=rng.choice([state.striker_id, state.non_striker_id]),
            )
        return DeliveryInput(is_no_ball=True, completed_runs=rng.choice([0, 0, 0, 1]), wicket=wicket)

    if rng.random() < 0.045:
        dismissal = rng.choices(
            [DismissalType.BOWLED, DismissalType.CAUGHT, DismissalType.LBW, DismissalType.RUN_OUT,
             DismissalType.STUMPED, DismissalType.HIT_WICKET],
            weights=[22, 34, 17, 14, 8, 5],
            k=1,
        )[0]
        dismissed = state.striker_id
        if dismissal is DismissalType.RUN_OUT and rng.random() < 0.35:
            dismissed = state.non_striker_id
        assert dismissed is not None
        return DeliveryInput(
            batter_runs=rng.choice([0, 0, 0, 1, 2]) if dismissal is DismissalType.RUN_OUT else 0,
            wicket=WicketInput(dismissal=dismissal, dismissed_batter_id=dismissed),
        )

    batter_runs = rng.choices([0, 1, 2, 3, 4, 6], weights=[42, 30, 12, 2, 10, 4], k=1)[0]
    return DeliveryInput(batter_runs=batter_runs)


def _cycle_result(db: Session, cycle_id: UUID) -> str:
    innings = db.scalars(
        select(Innings).where(Innings.cycle_id == cycle_id).order_by(Innings.innings_number.asc())
    ).all()
    if len(innings) != 2:
        raise ValueError("A completed match cycle must contain both innings")
    first, second = innings
    if second.runs > first.runs:
        remaining_wickets = max(0, len(second.batting_order) - 1 - second.wickets)
        winner = db.get(Team, second.batting_team_id)
        return f"{winner.name if winner else 'Away team'} won by {remaining_wickets} wickets"
    if first.runs > second.runs:
        margin = first.runs - second.runs
        winner = db.get(Team, first.batting_team_id)
        return f"{winner.name if winner else 'Home team'} won by {margin} runs"
    return "Match tied"


def _advance_completed_innings(db: Session, match: Match, innings: Innings) -> None:
    cycle = db.get(MatchCycle, innings.cycle_id)
    if cycle is None:
        raise ValueError("Current innings has no match cycle")
    if innings.innings_number == 1:
        first_runs = innings.runs
        _create_innings(
            db,
            match=match,
            cycle=cycle,
            innings_number=2,
            batting_team_id=innings.bowling_team_id,
            bowling_team_id=innings.batting_team_id,
            target=first_runs + 1,
        )
        return

    first = db.scalar(
        select(Innings).where(Innings.cycle_id == cycle.id, Innings.innings_number == 1)
    )
    if first is None:
        raise ValueError("Second innings has no first-innings result")
    if cycle.status != "completed":
        cycle.result = _cycle_result(db, cycle.id)
        cycle.status = "completed"
        cycle.completed_at = datetime.now(timezone.utc)
        match.status = "completed"
        return

    latest_cycle_number = db.scalar(
        select(MatchCycle.cycle_number)
        .where(MatchCycle.match_id == match.id)
        .order_by(MatchCycle.cycle_number.desc())
        .limit(1)
    ) or cycle.cycle_number
    _create_cycle(db, match, int(latest_cycle_number) + 1)


def step_simulator(
    db: Session,
    delivery_factory: Callable[[MatchState], DeliveryInput] | None = None,
    bowler_factory: Callable[[MatchState], str] | None = None,
) -> Ball | None:
    """Persist one delivery, or advance an already completed innings/cycle."""
    existing_match = db.scalar(select(Match).where(Match.slug == DEMO_SLUG))
    if existing_match is None:
        initialize_demo_match(db)
    db.rollback()
    with db.begin():
        match = db.scalar(select(Match).where(Match.slug == DEMO_SLUG).with_for_update())
        if match is None:
            raise ValueError("Demo match was not initialized")
        innings = ensure_current_innings(db, match)
        if innings.status != InningsStatus.IN_PROGRESS.value:
            _advance_completed_innings(db, match, innings)
            return None

        state = restore_innings_state(db, match, innings)
        lock_market_for_delivery(db, match, innings, state.current_over)
        at_new_over = bool(state.deliveries) and state.legal_balls > 0 and state.legal_balls % 6 == 0 and state.deliveries[-1].is_legal
        if at_new_over and len(state.bowler_ids) > 1:
            choose_bowler = bowler_factory or (
                lambda current: random.choice([bowler for bowler in current.bowler_ids if bowler != current.current_bowler_id])
            )
            state = set_current_bowler(state, choose_bowler(state))
        make_delivery = delivery_factory or (lambda current: generate_delivery(current, random.Random()))
        delivery = DeliveryInput.model_validate(make_delivery(state))
        result = process_delivery(state, delivery)
        seq = allocate_ball_sequence(db, match.id)
        wicket = delivery.wicket
        ball = Ball(
            match_id=match.id,
            innings_id=innings.id,
            seq=seq,
            over_number=state.current_over,
            ball_number=state.ball_in_current_over + 1,
            striker_id=state.striker_id or "",
            non_striker_id=state.non_striker_id or "",
            bowler_id=state.current_bowler_id,
            batter_runs=delivery.batter_runs,
            wide_runs=delivery.wide_runs,
            is_no_ball=delivery.is_no_ball,
            no_ball_runs=delivery.effective_no_ball_runs,
            completed_runs=delivery.completed_runs,
            bye_runs=delivery.bye_runs,
            leg_bye_runs=delivery.leg_bye_runs,
            extras={
                "wide": delivery.wide_runs,
                "no_ball": delivery.effective_no_ball_runs + (delivery.completed_runs if delivery.is_no_ball else 0),
                "bye": delivery.bye_runs,
                "leg_bye": delivery.leg_bye_runs,
            },
            total_runs=delivery.total_runs,
            wicket_type=wicket.dismissal.value if wicket else None,
            dismissed_batter_id=wicket.dismissed_batter_id if wicket else None,
            is_legal=delivery.is_legal,
            occurred_at=datetime.now(timezone.utc),
        )
        db.add(ball)
        innings.runs = result.state.total_runs
        innings.wickets = result.state.wickets
        innings.legal_balls = result.state.legal_balls
        innings.status = result.state.status.value
        match.status = "live"
        db.flush()
        if result.over_completed or result.innings_completed:
            try:
                settle_over_market(db, match.id, innings.id, state.current_over)
            except Exception:
                logger.exception(
                    "Prediction settlement failed",
                    extra={"match_id": str(match.id), "innings_id": str(innings.id), "over_number": state.current_over},
                )
                raise
            if result.over_completed and not result.innings_completed:
                ensure_market_for_over(db, match, innings, result.state.current_over)
        return ball


def prepare_demo_state(db: Session) -> Match:
    """Initialize the current innings and its next market before simulation starts."""
    match = db.scalar(select(Match).where(Match.slug == DEMO_SLUG))
    if match is None:
        match = initialize_demo_match(db)
    db.rollback()
    with db.begin():
        match = db.scalar(select(Match).where(Match.slug == DEMO_SLUG).with_for_update())
        if match is None:
            raise ValueError("Demo match was not initialized")
        innings = ensure_current_innings(db, match)
        if innings.status == InningsStatus.IN_PROGRESS.value:
            ensure_market_for_over(db, match, innings, innings.legal_balls // 6 + 1)
    return match


def restore_demo_state(db: Session) -> MatchState:
    match = db.scalar(select(Match).where(Match.slug == DEMO_SLUG))
    if match is None:
        match = initialize_demo_match(db)
    innings = ensure_current_innings(db, match)
    return restore_innings_state(db, match, innings)
