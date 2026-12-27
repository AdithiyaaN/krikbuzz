from datetime import datetime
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
    innings_number: int
    batting_team: TeamResponse
    bowling_team: TeamResponse
    runs: int
    wickets: int
    legal_balls: int
    overs: str
    target: int | None
    status: str
    striker_id: str | None
    non_striker_id: str | None
    current_bowler_id: str
    batters: dict[str, BatterStatistics]
    bowlers: dict[str, BowlerStatistics]
    extras: ExtrasBreakdown
    run_rate: float


class MatchDetail(BaseModel):
    id: UUID
    slug: str
    home_team: TeamResponse
    away_team: TeamResponse
    status: str
    venue: str
    scheduled_start: datetime
    current_innings: InningsDetail | None


class BallResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    match_id: UUID
    innings_id: UUID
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
