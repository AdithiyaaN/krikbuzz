from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field


class AskMatchRequest(BaseModel):
    question: str = Field(min_length=1, max_length=2000)


class AskMatchFact(BaseModel):
    key: str
    value: str
    source: str
    reference: str | None = None


class AskMatchResponse(BaseModel):
    answer: str
    match_id: UUID
    facts: list[AskMatchFact]
    provider: str
    model: str


class CommentaryResponse(BaseModel):
    commentary_id: UUID
    match_id: UUID
    ball_id: UUID | None
    commentary_seq: int
    commentary_type: str
    content: str
    provider: str
    model: str
    timestamp: datetime


class CommentaryReplayResponse(BaseModel):
    match_id: UUID
    since: int
    latest_commentary_seq: int
    next_since: int | None
    has_more: bool
    commentary: list[CommentaryResponse]
