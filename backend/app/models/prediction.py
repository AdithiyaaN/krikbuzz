from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import (
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class PredictionMarket(Base):
    __tablename__ = "prediction_markets"
    __table_args__ = (
        UniqueConstraint("match_id", "innings_id", "over_number", name="uq_prediction_market_over"),
        CheckConstraint("over_number > 0", name="positive_over_number"),
        CheckConstraint("status IN ('open', 'locked', 'settled')", name="status_values"),
        CheckConstraint("opening_total_runs >= 0", name="nonnegative_opening_total_runs"),
        CheckConstraint("actual_runs IS NULL OR actual_runs >= 0", name="nonnegative_actual_runs"),
        CheckConstraint(
            "(status = 'settled' AND actual_runs IS NOT NULL AND settled_at IS NOT NULL) OR "
            "(status <> 'settled' AND actual_runs IS NULL AND settled_at IS NULL)",
            name="settlement_fields_match_status",
        ),
        Index("ix_prediction_markets_match_status", "match_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    match_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("matches.id", ondelete="CASCADE"), nullable=False
    )
    innings_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("innings.id", ondelete="CASCADE"), nullable=False
    )
    over_number: Mapped[int] = mapped_column(Integer, nullable=False)
    opening_total_runs: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open", server_default="open")
    actual_runs: Mapped[int | None] = mapped_column(Integer)
    opened_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    locked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    settled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Prediction(Base):
    __tablename__ = "predictions"
    __table_args__ = (
        UniqueConstraint(
            "user_id", "match_id", "innings_id", "over_number", name="uq_prediction_user_match_innings_over"
        ),
        CheckConstraint("over_number > 0", name="positive_over_number"),
        CheckConstraint("bucket IN ('0-5', '6-10', '11+')", name="bucket_values"),
        CheckConstraint("settlement_status IN ('pending', 'settled')", name="settlement_status_values"),
        CheckConstraint("awarded_points IS NULL OR awarded_points >= 0", name="nonnegative_awarded_points"),
        CheckConstraint("result IS NULL OR result IN ('exact', 'adjacent', 'non_adjacent')", name="result_values"),
        CheckConstraint(
            "(settlement_status = 'pending' AND awarded_points IS NULL AND result IS NULL) OR "
            "(settlement_status = 'settled' AND awarded_points IS NOT NULL AND result IS NOT NULL)",
            name="prediction_settlement_fields_match_status",
        ),
        Index("ix_predictions_user_settlement", "user_id", "settlement_status"),
        Index("ix_predictions_market", "market_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    market_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("prediction_markets.id", ondelete="CASCADE"), nullable=False
    )
    user_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    match_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("matches.id", ondelete="CASCADE"), nullable=False
    )
    innings_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("innings.id", ondelete="CASCADE"), nullable=False
    )
    over_number: Mapped[int] = mapped_column(Integer, nullable=False)
    bucket: Mapped[str] = mapped_column(String(8), nullable=False)
    settlement_status: Mapped[str] = mapped_column(
        String(16), nullable=False, default="pending", server_default="pending"
    )
    result: Mapped[str | None] = mapped_column(String(16))
    awarded_points: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
