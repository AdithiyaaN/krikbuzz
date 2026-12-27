from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, Field, model_validator


class ChatMessageCreate(BaseModel):
    content: str = Field(min_length=1)

    @model_validator(mode="before")
    @classmethod
    def accept_contract_text_field(cls, value):
        if isinstance(value, dict) and "text" in value and "content" not in value:
            return {**value, "content": value["text"]}
        return value


class ChatMessageResponse(BaseModel):
    message_id: UUID
    match_id: UUID
    chat_seq: int
    user_id: UUID
    username: str
    content: str
    timestamp: datetime


class ChatReplayResponse(BaseModel):
    match_id: UUID
    since: int
    latest_chat_seq: int
    next_since: int | None
    has_more: bool
    messages: list[ChatMessageResponse]
