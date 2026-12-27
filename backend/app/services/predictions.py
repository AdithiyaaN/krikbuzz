from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import case, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.models.match import Ball, Innings, Match, MatchCycle
from app.models.prediction import Prediction, PredictionMarket
from app.models.user import User
from app.predictions import PredictionBucket, score_prediction


class PredictionError(ValueError):
    status_code = 400


class InvalidInnings(PredictionError):
    status_code = 404


class MarketNotFound(PredictionError):
    status_code = 404


class MarketNotOpen(PredictionError):
    status_code = 409


class CompletedOver(PredictionError):
    status_code = 409


class DuplicatePrediction(PredictionError):
    status_code = 409


def ensure_market_for_over(
    db: Session,
    match: Match,
    innings: Innings,
    over_number: int,
) -> PredictionMarket:
    market = db.scalar(
        select(PredictionMarket).where(
            PredictionMarket.match_id == match.id,
            PredictionMarket.innings_id == innings.id,
            PredictionMarket.over_number == over_number,
        )
    )
    if market is not None:
        return market

    first_ball_at = db.scalar(
        select(func.min(Ball.occurred_at)).where(
            Ball.innings_id == innings.id,
            Ball.over_number == over_number,
        )
    )
    over_runs = int(
        db.scalar(
            select(func.coalesce(func.sum(Ball.total_runs), 0)).where(
                Ball.innings_id == innings.id,
                Ball.over_number == over_number,
            )
        )
        or 0
    )
    market = PredictionMarket(
        match_id=match.id,
        innings_id=innings.id,
        over_number=over_number,
        opening_total_runs=innings.runs - over_runs,
        status="locked" if first_ball_at is not None else "open",
        locked_at=first_ball_at,
    )
    db.add(market)
    db.flush()
    return market


def lock_market_for_delivery(
    db: Session,
    match: Match,
    innings: Innings,
    over_number: int,
) -> PredictionMarket:
    market = ensure_market_for_over(db, match, innings, over_number)
    market = db.scalar(
        select(PredictionMarket)
        .where(PredictionMarket.id == market.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if market is None:
        raise MarketNotFound("Prediction market not found")
    if market.status == "settled":
        raise CompletedOver("This over has already been completed")
    if market.status == "open":
        market.status = "locked"
        market.locked_at = datetime.now(timezone.utc)
        db.flush()
    return market


def settle_over_market(
    db: Session,
    match_id: UUID,
    innings_id: UUID,
    over_number: int,
) -> PredictionMarket:
    market = db.scalar(
        select(PredictionMarket)
        .where(
            PredictionMarket.match_id == match_id,
            PredictionMarket.innings_id == innings_id,
            PredictionMarket.over_number == over_number,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if market is None:
        innings = db.get(Innings, innings_id)
        match = db.get(Match, match_id)
        if innings is None or match is None:
            raise MarketNotFound("Prediction market not found")
        market = ensure_market_for_over(db, match, innings, over_number)
        market = db.scalar(
            select(PredictionMarket)
            .where(PredictionMarket.id == market.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    if market is None:
        raise MarketNotFound("Prediction market not found")
    if market.status == "settled":
        return market

    persisted_over_runs = int(
        db.scalar(
            select(func.coalesce(func.sum(Ball.total_runs), 0)).where(
                Ball.match_id == match_id,
                Ball.innings_id == innings_id,
                Ball.over_number == over_number,
            )
        )
        or 0
    )
    innings = db.get(Innings, innings_id)
    if innings is None:
        raise MarketNotFound("Innings for prediction market not found")
    actual_runs = innings.runs - market.opening_total_runs
    if actual_runs != persisted_over_runs:
        raise PredictionError("Persisted innings total does not match the delivery total for this over")
    if market.status == "open":
        market.locked_at = market.locked_at or datetime.now(timezone.utc)
    predictions = db.scalars(
        select(Prediction).where(Prediction.market_id == market.id).with_for_update()
    ).all()
    for prediction in predictions:
        if prediction.settlement_status == "settled":
            continue
        result, points = score_prediction(prediction.bucket, actual_runs)
        prediction.settlement_status = "settled"
        prediction.result = result
        prediction.awarded_points = points

    market.status = "settled"
    market.actual_runs = actual_runs
    market.settled_at = datetime.now(timezone.utc)
    db.flush()
    return market


def submit_prediction(
    db: Session,
    *,
    match: Match,
    user: User,
    innings_id: UUID,
    over_number: int,
    bucket: PredictionBucket,
) -> Prediction:
    innings = db.scalar(
        select(Innings).where(Innings.id == innings_id, Innings.match_id == match.id)
    )
    if innings is None:
        raise InvalidInnings("Innings does not belong to this match")
    if innings.status == "completed" or innings.legal_balls >= over_number * 6:
        raise CompletedOver("This over has already been completed")

    market = db.scalar(
        select(PredictionMarket)
        .where(
            PredictionMarket.match_id == match.id,
            PredictionMarket.innings_id == innings.id,
            PredictionMarket.over_number == over_number,
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if market is None:
        raise MarketNotFound("Prediction market not found")
    if market.status == "open":
        first_ball_at = db.scalar(
            select(func.min(Ball.occurred_at)).where(
                Ball.match_id == match.id,
                Ball.innings_id == innings.id,
                Ball.over_number == over_number,
            )
        )
        if first_ball_at is not None:
            market.status = "locked"
            market.locked_at = first_ball_at
            db.commit()
            raise MarketNotOpen("This prediction market is locked because the over has started")
    if market.status == "settled":
        raise CompletedOver("This over has already been completed")
    if market.status != "open":
        raise MarketNotOpen("This prediction market is locked")

    existing = db.scalar(
        select(Prediction.id).where(
            Prediction.user_id == user.id,
            Prediction.match_id == match.id,
            Prediction.innings_id == innings.id,
            Prediction.over_number == over_number,
        )
    )
    if existing is not None:
        raise DuplicatePrediction("You already predicted this over")

    prediction = Prediction(
        market_id=market.id,
        user_id=user.id,
        match_id=match.id,
        innings_id=innings.id,
        over_number=over_number,
        bucket=bucket.value,
    )
    db.add(prediction)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise DuplicatePrediction("You already predicted this over") from None
    db.refresh(prediction)
    return prediction


def list_markets(db: Session, match: Match) -> list[tuple[PredictionMarket, int, int]]:
    return db.execute(
        select(PredictionMarket, Innings.innings_number, MatchCycle.cycle_number)
        .join(Innings, Innings.id == PredictionMarket.innings_id)
        .join(MatchCycle, MatchCycle.id == Innings.cycle_id)
        .where(PredictionMarket.match_id == match.id)
        .order_by(MatchCycle.cycle_number, Innings.innings_number, PredictionMarket.over_number)
    ).all()


def list_user_predictions(db: Session, match: Match, user: User):
    return db.execute(
        select(Prediction, PredictionMarket, Innings.innings_number, MatchCycle.cycle_number)
        .join(PredictionMarket, PredictionMarket.id == Prediction.market_id)
        .join(Innings, Innings.id == Prediction.innings_id)
        .join(MatchCycle, MatchCycle.id == Innings.cycle_id)
        .where(Prediction.match_id == match.id, Prediction.user_id == user.id)
        .order_by(MatchCycle.cycle_number, Innings.innings_number, Prediction.over_number)
    ).all()


def leaderboard_rows(db: Session, *, limit: int, offset: int, match_id: UUID | None = None) -> list[dict[str, object]]:
    exact = func.count(case((Prediction.result == "exact", Prediction.id), else_=None))
    adjacent = func.count(case((Prediction.result == "adjacent", Prediction.id), else_=None))
    settled = func.count(case((Prediction.settlement_status == "settled", Prediction.id), else_=None))
    successes = func.count(
        case((Prediction.result.in_(("exact", "adjacent")), Prediction.id), else_=None)
    )
    points = func.coalesce(func.sum(Prediction.awarded_points), 0)
    submitted = func.count(Prediction.id)
    query = (
        select(User.id, User.username, points, submitted, settled, exact, adjacent, successes)
        .join(Prediction, Prediction.user_id == User.id)
        .group_by(User.id, User.username)
    )
    if match_id is not None:
        query = query.where(Prediction.match_id == match_id)
    rows = db.execute(
        query.order_by(points.desc(), User.username.asc(), User.id.asc()).limit(limit).offset(offset)
    ).all()
    return [
        {
            "user_id": user_id,
            "username": username,
            "total_points": int(total_points),
            "predictions": int(prediction_count),
            "settled_predictions": int(settled_count),
            "exact_predictions": int(exact_count),
            "adjacent_predictions": int(adjacent_count),
            "success_rate": round((int(success_count) / int(settled_count) * 100), 2)
            if settled_count
            else 0.0,
        }
        for user_id, username, total_points, prediction_count, settled_count, exact_count, adjacent_count, success_count in rows
    ]
