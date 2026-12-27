from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, CheckConstraint, DateTime, ForeignKey, Index, Integer, String, Text, UniqueConstraint, Uuid, func
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Commentary(Base):
    """A durable commentary job and its eventual generated commentary record."""

    __tablename__ = "ai_commentary"
    __table_args__ = (
        UniqueConstraint("ball_id", name="uq_ai_commentary_ball"),
        UniqueConstraint("match_id", "commentary_seq", name="uq_ai_commentary_match_seq"),
        CheckConstraint("generation_status IN ('pending', 'processing', 'completed', 'failed')", name="generation_status_values"),
        CheckConstraint("attempt_count >= 0 AND max_attempts > 0", name="valid_attempt_counts"),
        CheckConstraint(
            "(generation_status = 'completed' AND commentary_seq IS NOT NULL AND content IS NOT NULL) OR "
            "(generation_status <> 'completed' AND commentary_seq IS NULL AND content IS NULL)",
            name="completed_commentary_fields",
        ),
        Index("ix_ai_commentary_pending", "generation_status", "available_at", "created_at"),
        Index("ix_ai_commentary_match_status", "match_id", "generation_status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    match_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("matches.id", ondelete="CASCADE"), nullable=False)
    ball_id: Mapped[UUID | None] = mapped_column(Uuid(as_uuid=True), ForeignKey("balls.id", ondelete="CASCADE"))
    commentary_type: Mapped[str] = mapped_column(String(32), nullable=False)
    commentary_seq: Mapped[int | None] = mapped_column(BigInteger)
    content: Mapped[str | None] = mapped_column(Text)
    provider: Mapped[str | None] = mapped_column(String(80))
    model: Mapped[str | None] = mapped_column(String(160))
    generation_status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending", server_default="pending")
    attempt_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    max_attempts: Mapped[int] = mapped_column(Integer, nullable=False, default=4, server_default="4")
    available_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    locked_by: Mapped[str | None] = mapped_column(String(100))
    last_error: Mapped[str | None] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class CommentaryCursor(Base):
    """Transactional scanner cursor so persisted deliveries are only scheduled once."""

    __tablename__ = "ai_commentary_cursors"

    match_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("matches.id", ondelete="CASCADE"), primary_key=True)
    last_ball_seq: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0, server_default="0")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, server_default=func.now(), onupdate=func.now())


class AiRateLimitLock(Base):
    __tablename__ = "ai_rate_limit_locks"

    user_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), primary_key=True)
    window_started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    request_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
