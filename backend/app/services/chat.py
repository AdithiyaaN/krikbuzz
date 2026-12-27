from datetime import datetime, timedelta, timezone
from uuid import UUID

from sqlalchemy import Sequence, func, select, text
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import Session

from app.models.chat import ChatMessage, ChatRateLimitLock
from app.models.user import User


class ChatRateLimited(Exception):
    pass


def recent_user_messages(db: Session, user_id: UUID) -> list[str]:
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=10)
    return list(db.scalars(
        select(ChatMessage.content).where(ChatMessage.user_id == user_id, ChatMessage.created_at > cutoff)
        .order_by(ChatMessage.created_at.desc()).limit(5)
    ).all())


def check_chat_rate_limit(db: Session, user_id: UUID) -> None:
    """Fast preflight before moderation; create_message repeats this atomically."""
    cutoff = datetime.now(timezone.utc) - timedelta(seconds=10)
    recent_count = db.scalar(
        select(func.count()).select_from(ChatMessage).where(
            ChatMessage.user_id == user_id,
            ChatMessage.created_at > cutoff,
        )
    ) or 0
    # Do not leave a read transaction open while awaiting an external provider.
    db.rollback()
    if recent_count >= 5:
        raise ChatRateLimited


def _lock_user_rate_window(db: Session, user_id: UUID) -> datetime:
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        db.execute(pg_insert(ChatRateLimitLock).values(user_id=user_id).on_conflict_do_nothing())
        db.execute(select(ChatRateLimitLock).where(ChatRateLimitLock.user_id == user_id).with_for_update()).scalar_one()
        return db.scalar(select(func.clock_timestamp()))
    lock = db.get(ChatRateLimitLock, user_id)
    if lock is None:
        db.add(ChatRateLimitLock(user_id=user_id))
        db.flush()
    return datetime.now(timezone.utc)


def _allocate_chat_seq(db: Session, match_id: UUID) -> int:
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        db.execute(text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"), {"key": f"krikbuzz:chat-seq:{match_id}"})
        seq = Sequence(f"chat_seq_{match_id.hex}")
        # Persist sequence creation independently, so an allocation rollback
        # on the first-ever message cannot remove the sequence and reuse 1.
        bind = db.get_bind()
        with bind.begin() as connection:
            seq.create(connection, checkfirst=True)
        return int(db.scalar(select(seq.next_value())))
    current = db.scalar(select(func.max(ChatMessage.chat_seq)).where(ChatMessage.match_id == match_id)) or 0
    return int(current) + 1


def create_message(db: Session, *, match_id: UUID, user: User, content: str, moderation_reason: str) -> ChatMessage:
    now = _lock_user_rate_window(db, user.id)
    recent_count = db.scalar(
        select(func.count()).select_from(ChatMessage).where(
            ChatMessage.user_id == user.id,
            ChatMessage.created_at > now - timedelta(seconds=10),
        )
    ) or 0
    if recent_count >= 5:
        db.rollback()
        raise ChatRateLimited
    message = ChatMessage(
        match_id=match_id,
        user_id=user.id,
        chat_seq=_allocate_chat_seq(db, match_id),
        content=content,
        moderation_status="approved",
        moderation_metadata={"reason": moderation_reason},
        created_at=now,
    )
    db.add(message)
    db.commit()
    db.refresh(message)
    return message


def list_messages(db: Session, match_id: UUID, *, since: int, limit: int) -> tuple[list[tuple[ChatMessage, str]], int, bool]:
    rows = db.execute(
        select(ChatMessage, User.username)
        .join(User, User.id == ChatMessage.user_id)
        .where(ChatMessage.match_id == match_id, ChatMessage.chat_seq > since)
        .order_by(ChatMessage.chat_seq.asc()).limit(limit + 1)
    ).all()
    has_more = len(rows) > limit
    page = rows[:limit]
    latest = int(db.scalar(select(func.max(ChatMessage.chat_seq)).where(ChatMessage.match_id == match_id)) or 0)
    return page, latest, has_more
