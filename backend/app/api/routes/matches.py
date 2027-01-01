from uuid import UUID

from fastapi import Request, APIRouter, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.match import Ball, Innings, Match, MatchCycle, Team
from app.schemas.matches import (
    BallReplayResponse,
    BallResponse,
    BatterDetail,
    CompletedInningsSummary,
    CompletedMatchCycle,
    CompletedMatchCyclePage,
    CurrentScoreResponse,
    InningsDetail,
    MatchDetail,
    MatchCycleDetail,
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


def _innings_detail(db: Session, match: Match, innings: Innings) -> InningsDetail:
    state = restore_innings_state(db, match, innings)
    stats = calculate_statistics(state)
    dismissals = {
        record.wicket.dismissed_batter_id: (record.wicket.dismissal.value, record.bowler_id)
        for record in state.deliveries
        if record.wicket is not None
    }
    yet_to_bat_ids = list(state.batting_order[state.next_batter_index :])
    batters: dict[str, BatterDetail] = {}
    for batter_id, statistics in stats.batters.items():
        if batter_id == state.striker_id:
            batter_status = "striker"
        elif batter_id == state.non_striker_id:
            batter_status = "non_striker"
        elif batter_id in state.dismissed_batter_ids:
            batter_status = "dismissed"
        else:
            batter_status = "yet_to_bat"
        dismissal_type, dismissed_by = dismissals.get(batter_id, (None, None))
        batters[batter_id] = BatterDetail(
            **statistics.model_dump(),
            status=batter_status,
            dismissal_type=dismissal_type,
            dismissed_by_bowler_id=dismissed_by,
        )
    return InningsDetail(
        id=innings.id,
        cycle_id=innings.cycle_id,
        innings_number=innings.innings_number,
        batting_team=_team_response(db, innings.batting_team_id),
        bowling_team=_team_response(db, innings.bowling_team_id),
        runs=state.total_runs,
        wickets=state.wickets,
        legal_balls=state.legal_balls,
        overs=format_overs(state.legal_balls),
        overs_limit=innings.overs_limit,
        target=innings.target,
        status=state.status.value,
        striker_id=state.striker_id,
        non_striker_id=state.non_striker_id,
        current_bowler_id=state.current_bowler_id,
        dismissed_batter_ids=list(state.dismissed_batter_ids),
        yet_to_bat_ids=yet_to_bat_ids,
        batters=batters,
        bowlers=stats.bowlers,
        extras=stats.extras,
        run_rate=stats.run_rate,
    )


@router.get("", response_model=list[MatchListItem])
async def list_matches(request: Request) -> list[MatchListItem]:
    def operation(db: Session):
        matches = db.scalars(select(Match).order_by(Match.scheduled_start.desc(), Match.slug.asc())).all()
        return [_match_list_item(db, match) for match in matches]

    return await request.app.state.database.session(operation)


@router.get("/cycles/completed", response_model=CompletedMatchCyclePage)
async def completed_match_cycles(
    request: Request,
    limit: int = Query(default=15, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
) -> CompletedMatchCyclePage:
    """Return persisted historical cycles independently of the match's current cycle."""
    limit = min(limit, request.app.state.settings.match_cycle_retention_per_fixture)

    def operation(db: Session):
        # Cycle rows and their innings are read in separate statements while
        # the retention worker may cascade-delete older cycles concurrently.
        if db.get_bind().dialect.name == "postgresql":
            db.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        completed_filter = MatchCycle.status == "completed"
        total = min(
            int(db.scalar(select(func.count()).select_from(MatchCycle).where(completed_filter)) or 0),
            request.app.state.settings.match_cycle_retention_per_fixture,
        )
        rows = db.execute(
            select(MatchCycle, Match)
            .join(Match, Match.id == MatchCycle.match_id)
            .where(completed_filter)
            .order_by(func.coalesce(MatchCycle.completed_at, MatchCycle.started_at).desc(), MatchCycle.id.desc())
            .offset(offset)
            .limit(limit)
        ).all()
        cycles: list[CompletedMatchCycle] = []
        for cycle, match in rows:
            innings_rows = db.scalars(
                select(Innings)
                .where(Innings.cycle_id == cycle.id)
                .order_by(Innings.innings_number.asc())
            ).all()
            cycles.append(
                CompletedMatchCycle(
                    id=cycle.id,
                    match_id=match.id,
                    slug=match.slug,
                    cycle_number=cycle.cycle_number,
                    result=cycle.result,
                    venue=match.venue,
                    started_at=cycle.started_at,
                    completed_at=cycle.completed_at,
                    home_team=_team_response(db, match.home_team_id),
                    away_team=_team_response(db, match.away_team_id),
                    innings=[
                        CompletedInningsSummary(
                            id=innings.id,
                            innings_number=innings.innings_number,
                            batting_team=_team_response(db, innings.batting_team_id),
                            runs=innings.runs,
                            wickets=innings.wickets,
                            legal_balls=innings.legal_balls,
                            overs=format_overs(innings.legal_balls),
                        )
                        for innings in innings_rows
                    ],
                )
            )
        return CompletedMatchCyclePage(
            cycles=cycles,
            total=total,
            limit=limit,
            offset=offset,
            has_more=offset + len(cycles) < total,
        )

    return await request.app.state.database.session(operation)


@router.get("/{match_id}", response_model=MatchDetail)
async def match_detail(request: Request, match_id: str, cycle_id: UUID | None = None) -> MatchDetail:
    def operation(db: Session):
        # Detail reconstruction reads the innings summary and its delivery log
        # in separate SQL statements. Pin both reads to one PostgreSQL snapshot
        # so a concurrent simulator commit cannot make them appear inconsistent.
        if db.get_bind().dialect.name == "postgresql":
            db.connection(execution_options={"isolation_level": "REPEATABLE READ"})
        match = _lookup_match(db, match_id)
        current = db.get(Innings, match.current_innings_id) if match.current_innings_id else None
        cycle = db.get(MatchCycle, cycle_id) if cycle_id is not None else (db.get(MatchCycle, current.cycle_id) if current else None)
        if cycle is not None and cycle.match_id != match.id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Match cycle not found")
        if cycle_id is not None and cycle is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Match cycle not found")
        cycle_innings = (
            db.scalars(
                select(Innings)
                .where(Innings.cycle_id == cycle.id)
                .order_by(Innings.innings_number.asc())
            ).all()
            if cycle is not None
            else []
        )
        if cycle_id is not None:
            current = cycle_innings[-1] if cycle_innings else None
        innings_details = [_innings_detail(db, match, innings) for innings in cycle_innings]
        current_detail = next((innings for innings in innings_details if innings.id == current.id), None) if current else None
        return MatchDetail(
            id=match.id,
            slug=match.slug,
            home_team=_team_response(db, match.home_team_id),
            away_team=_team_response(db, match.away_team_id),
            status="completed" if cycle is not None and cycle.status == "completed" else match.status,
            venue=match.venue,
            scheduled_start=match.scheduled_start,
            current_innings=current_detail,
            cycle=(
                MatchCycleDetail(
                    id=cycle.id,
                    cycle_number=cycle.cycle_number,
                    status=cycle.status,
                    result=cycle.result,
                    started_at=cycle.started_at,
                    completed_at=cycle.completed_at,
                    innings=innings_details,
                )
                if cycle is not None
                else None
            ),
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
        rows = db.execute(
            select(Ball, Innings.cycle_id, MatchCycle.cycle_number)
            .join(Innings, Innings.id == Ball.innings_id)
            .join(MatchCycle, MatchCycle.id == Innings.cycle_id)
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
            next_since=page[-1][0].seq if has_more and page else None,
            has_more=has_more,
            balls=[
                BallResponse.model_validate(
                    {
                        **{name: getattr(ball, name) for name in BallResponse.model_fields if hasattr(ball, name)},
                        "cycle_id": cycle_id,
                        "cycle_number": cycle_number,
                    },
                    from_attributes=True,
                )
                for ball, cycle_id, cycle_number in page
            ],
        )

    return await request.app.state.database.session(operation)
