from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict

from app.cricket.statistics import BatterStatistics, BowlerStatistics, ExtrasBreakdown


class TeamResponse(BaseModel):
    id: UUID
    name: str
    short_name: str
    logo_url: str | None


class CurrentScoreResponse(BaseModel):
    innings_number: int
    runs: int
    wickets: int
    legal_balls: int
    overs: str


class BatterDetail(BatterStatistics):
    status: Literal["striker", "non_striker", "dismissed", "yet_to_bat"]
    dismissal_type: str | None = None
    dismissed_by_bowler_id: str | None = None


class MatchListItem(BaseModel):
    id: UUID
    slug: str
    home_team: TeamResponse
    away_team: TeamResponse
    status: str
    current_score: CurrentScoreResponse | None
    current_innings: int | None
    venue: str
    scheduled_start: datetime


class InningsDetail(BaseModel):
    id: UUID
    cycle_id: UUID
    innings_number: int
    batting_team: TeamResponse
    bowling_team: TeamResponse
    runs: int
    wickets: int
    legal_balls: int
    overs: str
    overs_limit: int
    target: int | None
    status: str
    striker_id: str | None
    non_striker_id: str | None
    current_bowler_id: str
    dismissed_batter_ids: list[str]
    yet_to_bat_ids: list[str]
    batters: dict[str, BatterDetail]
    bowlers: dict[str, BowlerStatistics]
    extras: ExtrasBreakdown
    run_rate: float


class MatchCycleDetail(BaseModel):
    id: UUID
    cycle_number: int
    status: str
    result: str | None
    started_at: datetime
    completed_at: datetime | None
    innings: list[InningsDetail]


class CompletedInningsSummary(BaseModel):
    id: UUID
    innings_number: int
    batting_team: TeamResponse
    runs: int
    wickets: int
    legal_balls: int
    overs: str


class CompletedMatchCycle(BaseModel):
    id: UUID
    match_id: UUID
    slug: str
    cycle_number: int
    result: str | None
    venue: str
    started_at: datetime
    completed_at: datetime | None
    home_team: TeamResponse
    away_team: TeamResponse
    innings: list[CompletedInningsSummary]


class CompletedMatchCyclePage(BaseModel):
    cycles: list[CompletedMatchCycle]
    total: int
    limit: int
    offset: int
    has_more: bool


class MatchDetail(BaseModel):
    id: UUID
    slug: str
    home_team: TeamResponse
    away_team: TeamResponse
    status: str
    venue: str
    scheduled_start: datetime
    current_innings: InningsDetail | None
    cycle: MatchCycleDetail | None = None


class BallResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    match_id: UUID
    innings_id: UUID
    cycle_id: UUID
    cycle_number: int
    seq: int
    over_number: int
    ball_number: int
    striker_id: str
    non_striker_id: str
    bowler_id: str
    batter_runs: int
    extras: dict[str, int]
    total_runs: int
    wicket_type: str | None
    dismissed_batter_id: str | None
    is_legal: bool
    occurred_at: datetime


class BallReplayResponse(BaseModel):
    match_id: UUID
    since: int
    latest_seq: int
    next_since: int | None
    has_more: bool
    balls: list[BallResponse]


class SimulatorStartResponse(BaseModel):
    status: str
