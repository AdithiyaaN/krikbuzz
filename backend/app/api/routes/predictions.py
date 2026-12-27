from fastapi import Request, APIRouter, HTTPException, Query, status
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser
from app.api.routes.matches import _lookup_match
from app.models.match import Match
from app.schemas.predictions import (
    LeaderboardEntry,
    LeaderboardResponse,
    MyPredictionResponse,
    PredictionCreate,
    PredictionMarketResponse,
    PredictionResponse,
)
from app.services.predictions import (
    PredictionError,
    leaderboard_rows,
    list_markets,
    list_user_predictions,
    submit_prediction,
)

router = APIRouter(tags=["predictions and leaderboard"])


@router.get("/matches/{match_id}/predictions/markets", response_model=list[PredictionMarketResponse])
async def prediction_markets(request: Request, match_id: str) -> list[PredictionMarketResponse]:
    def operation(db: Session):
        match: Match = _lookup_match(db, match_id)
        rows = list_markets(db, match)
        return [
            PredictionMarketResponse(
                id=market.id,
                match_id=market.match_id,
                innings_id=market.innings_id,
                cycle_number=cycle_number,
                innings_number=innings_number,
                over_number=market.over_number,
                status=market.status,
                actual_runs=market.actual_runs,
                opened_at=market.opened_at,
                locked_at=market.locked_at,
                settled_at=market.settled_at,
            )
            for market, innings_number, cycle_number in rows
        ]

    return await request.app.state.database.session(operation)


@router.post(
    "/matches/{match_id}/predictions",
    response_model=PredictionResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_prediction(
    request: Request,
    match_id: str,
    payload: PredictionCreate,
    current_user: CurrentUser,
) -> PredictionResponse:
    def operation(db: Session):
        match: Match = _lookup_match(db, match_id)
        try:
            prediction = submit_prediction(
                db,
                match=match,
                user=current_user,
                innings_id=payload.innings_id,
                over_number=payload.over_number,
                bucket=payload.bucket,
            )
        except PredictionError as error:
            raise HTTPException(status_code=error.status_code, detail=str(error)) from None
        return PredictionResponse.model_validate(prediction)

    return await request.app.state.database.session(operation)


@router.get("/matches/{match_id}/predictions/me", response_model=list[MyPredictionResponse])
async def my_predictions(
    request: Request,
    match_id: str,
    current_user: CurrentUser,
) -> list[MyPredictionResponse]:
    def operation(db: Session):
        match = _lookup_match(db, match_id)
        return [
            MyPredictionResponse(
                **PredictionResponse.model_validate(prediction).model_dump(),
                cycle_number=cycle_number,
                innings_number=innings_number,
                market_status=market.status,
                actual_runs=market.actual_runs,
            )
            for prediction, market, innings_number, cycle_number in list_user_predictions(db, match, current_user)
        ]

    return await request.app.state.database.session(operation)


@router.get("/leaderboard", response_model=LeaderboardResponse)
async def leaderboard(
    request: Request,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> LeaderboardResponse:
    def operation(db: Session):
        rows = leaderboard_rows(db, limit=limit, offset=offset)
        items = [LeaderboardEntry(rank=offset + index + 1, **row) for index, row in enumerate(rows)]
        return LeaderboardResponse(items=items, limit=limit, offset=offset)

    return await request.app.state.database.session(operation)


@router.get("/matches/{match_id}/leaderboard", response_model=LeaderboardResponse)
async def match_leaderboard(
    request: Request,
    match_id: str,
    limit: int = Query(default=50, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> LeaderboardResponse:
    def operation(db: Session):
        match = _lookup_match(db, match_id)
        rows = leaderboard_rows(db, limit=limit, offset=offset, match_id=match.id)
        items = [LeaderboardEntry(rank=offset + index + 1, **row) for index, row in enumerate(rows)]
        return LeaderboardResponse(items=items, limit=limit, offset=offset)

    return await request.app.state.database.session(operation)
