from uuid import UUID

from fastapi import Request, APIRouter, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.match import Ball, Innings, Match, Team
from app.schemas.matches import (
    BallReplayResponse,
    BallResponse,
    CurrentScoreResponse,
    InningsDetail,
    MatchDetail,
    MatchListItem,
    TeamResponse,
)
from app.services.matches import restore_innings_state
from app.cricket.statistics import calculate_statistics, format_overs

router = APIRouter(prefix="/matches", tags=["matches"])


def _lookup_match(db: Session, match_identifier: str) -> Match:
    try:
        match_uuid = UUID(match_identifier)
    except ValueError:
        match_uuid = None
    query = select(Match).where(Match.id == match_uuid) if match_uuid else select(Match).where(Match.slug == match_identifier)
    match = db.scalar(query)
    if match is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Match not found")
    return match


def _team_response(db: Session, team_id: UUID) -> TeamResponse:
    team = db.get(Team, team_id)
    if team is None:
        raise HTTPException(status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail="Match team is missing")
    return TeamResponse.model_validate(team, from_attributes=True)


def _match_list_item(db: Session, match: Match) -> MatchListItem:
    current = db.get(Innings, match.current_innings_id) if match.current_innings_id else None
    score = None
    if current is not None:
        score = CurrentScoreResponse(
            innings_number=current.innings_number,
            runs=current.runs,
            wickets=current.wickets,
            legal_balls=current.legal_balls,
            overs=format_overs(current.legal_balls),
        )
    return MatchListItem(
        id=match.id,
        slug=match.slug,
        home_team=_team_response(db, match.home_team_id),
        away_team=_team_response(db, match.away_team_id),
        status=match.status,
        current_score=score,
        current_innings=current.innings_number if current else None,
        venue=match.venue,
        scheduled_start=match.scheduled_start,
    )


@router.get("", response_model=list[MatchListItem])
async def list_matches(request: Request) -> list[MatchListItem]:
    def operation(db: Session):
        matches = db.scalars(select(Match).order_by(Match.scheduled_start.desc(), Match.slug.asc())).all()
        return [_match_list_item(db, match) for match in matches]

    return await request.app.state.database.session(operation)


@router.get("/{match_id}", response_model=MatchDetail)
async def match_detail(request: Request, match_id: str) -> MatchDetail:
    def operation(db: Session):
        match = _lookup_match(db, match_id)
        current = db.get(Innings, match.current_innings_id) if match.current_innings_id else None
        current_detail = None
        if current is not None:
            state = restore_innings_state(db, match, current)
            stats = calculate_statistics(state)
            current_detail = InningsDetail(
                id=current.id,
                innings_number=current.innings_number,
                batting_team=_team_response(db, current.batting_team_id),
                bowling_team=_team_response(db, current.bowling_team_id),
                runs=state.total_runs,
                wickets=state.wickets,
                legal_balls=state.legal_balls,
                overs=format_overs(state.legal_balls),
                target=current.target,
                status=state.status.value,
                striker_id=state.striker_id,
                non_striker_id=state.non_striker_id,
                current_bowler_id=state.current_bowler_id,
                batters=stats.batters,
                bowlers=stats.bowlers,
                extras=stats.extras,
                run_rate=stats.run_rate,
            )
        return MatchDetail(
            id=match.id,
            slug=match.slug,
            home_team=_team_response(db, match.home_team_id),
            away_team=_team_response(db, match.away_team_id),
            status=match.status,
            venue=match.venue,
            scheduled_start=match.scheduled_start,
            current_innings=current_detail,
        )

    return await request.app.state.database.session(operation)


@router.get("/{match_id}/balls", response_model=BallReplayResponse)
async def replay_balls(
    request: Request,
    match_id: str,
    since: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
) -> BallReplayResponse:
    def operation(db: Session):
        match = _lookup_match(db, match_id)
        rows = db.scalars(
            select(Ball)
            .where(Ball.match_id == match.id, Ball.seq > since)
            .order_by(Ball.seq.asc())
            .limit(limit + 1)
        ).all()
        has_more = len(rows) > limit
        page = rows[:limit]
        latest_seq = int(db.scalar(select(func.max(Ball.seq)).where(Ball.match_id == match.id)) or 0)
        return BallReplayResponse(
            match_id=match.id,
            since=since,
            latest_seq=latest_seq,
            next_since=page[-1].seq if has_more and page else None,
            has_more=has_more,
            balls=[BallResponse.model_validate(ball) for ball in page],
        )

    return await request.app.state.database.session(operation)
