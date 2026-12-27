from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.predictions import PredictionBucket


class PredictionCreate(BaseModel):
    innings_id: UUID
    over_number: int = Field(ge=1)
    bucket: PredictionBucket

    @model_validator(mode="before")
    @classmethod
    def accept_contract_field_names(cls, value):
        if not isinstance(value, dict):
            return value
        data = dict(value)
        if "innings" in data and "innings_id" not in data:
            data["innings_id"] = data.pop("innings")
        if "over" in data and "over_number" not in data:
            data["over_number"] = data.pop("over")
        return data


class PredictionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    market_id: UUID
    match_id: UUID
    innings_id: UUID
    over_number: int
    bucket: PredictionBucket
    settlement_status: str
    result: str | None
    awarded_points: int | None
    created_at: datetime


class PredictionMarketResponse(BaseModel):
    id: UUID
    match_id: UUID
    innings_id: UUID
    cycle_number: int
    innings_number: int
    over_number: int
    status: str
    actual_runs: int | None
    opened_at: datetime
    locked_at: datetime | None
    settled_at: datetime | None


class MyPredictionResponse(PredictionResponse):
    cycle_number: int
    innings_number: int
    market_status: str
    actual_runs: int | None


class LeaderboardEntry(BaseModel):
    rank: int
    user_id: UUID
    username: str
    total_points: int
    predictions: int
    settled_predictions: int
    exact_predictions: int
    adjacent_predictions: int
    success_rate: float


class LeaderboardResponse(BaseModel):
    items: list[LeaderboardEntry]
    limit: int
    offset: int
