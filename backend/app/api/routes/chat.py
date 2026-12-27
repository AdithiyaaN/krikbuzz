from fastapi import APIRouter, HTTPException, Query, Request, status
from sqlalchemy.orm import Session

from app.api.dependencies import CurrentUser
from app.api.routes.matches import _lookup_match
from app.models.match import Match
from app.schemas.chat import ChatMessageCreate, ChatMessageResponse, ChatReplayResponse
from app.services.chat import ChatRateLimited, check_chat_rate_limit, create_message, list_messages, recent_user_messages
from app.services.moderation import ModerationUnavailable
from app.services.websocket import publish_chat_notification

router = APIRouter(tags=["match chat"])


def _response(message, username: str) -> ChatMessageResponse:
    return ChatMessageResponse(
        message_id=message.id,
        match_id=message.match_id,
        chat_seq=message.chat_seq,
        user_id=message.user_id,
        username=username,
        content=message.content,
        timestamp=message.created_at,
    )


@router.get("/matches/{match_id}/chat", response_model=ChatReplayResponse)
async def get_chat(
    request: Request,
    match_id: str,
    since: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=500),
) -> ChatReplayResponse:
    def operation(db: Session):
        match: Match = _lookup_match(db, match_id)
        rows, latest, has_more = list_messages(db, match.id, since=since, limit=limit)
        page = [_response(message, username) for message, username in rows]
        return ChatReplayResponse(
            match_id=match.id,
            since=since,
            latest_chat_seq=latest,
            next_since=page[-1].chat_seq if has_more and page else None,
            has_more=has_more,
            messages=page,
        )

    return await request.app.state.database.session(operation)


@router.post("/matches/{match_id}/chat", response_model=ChatMessageResponse, status_code=status.HTTP_201_CREATED)
async def post_chat(
    match_id: str,
    payload: ChatMessageCreate,
    request: Request,
    current_user: CurrentUser,
) -> ChatMessageResponse:
    content = payload.content.strip()
    if not content:
        raise HTTPException(status_code=422, detail="Message cannot be empty")
    if len(content) > request.app.state.settings.chat_max_message_length:
        raise HTTPException(status_code=422, detail="Message exceeds the maximum length")
    def preflight(db: Session):
        resolved_id = _lookup_match(db, match_id).id
        try:
            check_chat_rate_limit(db, current_user.id)
        except ChatRateLimited:
            raise HTTPException(status_code=429, detail="Chat rate limit exceeded; try again shortly") from None
        return resolved_id, recent_user_messages(db, current_user.id)

    resolved_id, recent = await request.app.state.database.session(preflight)
    moderator = request.app.state.chat_moderator
    try:
        decision = await moderator.review(content, recent)
    except ModerationUnavailable:
        raise HTTPException(
            status_code=503,
            detail="Chat moderation is temporarily unavailable. Please try again shortly.",
            headers={"Retry-After": "2"},
        ) from None
    if not decision.allowed:
        raise HTTPException(status_code=422, detail="Message blocked by content moderation")
    def persist(db: Session):
        try:
            message = create_message(
                db,
                match_id=resolved_id,
                user=current_user,
                content=content,
                moderation_reason=decision.category or decision.reason or "approved",
            )
        except ChatRateLimited:
            raise HTTPException(status_code=429, detail="Chat rate limit exceeded; try again shortly") from None
        return _response(message, current_user.username)

    response = await request.app.state.database.session(persist)
    await request.app.state.database.run(publish_chat_notification, request.app.state.engine, resolved_id, response.chat_seq)
    return response
