from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    JSON,
    String,
    Uuid,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class Team(Base):
    __tablename__ = "teams"
    __table_args__ = (
        UniqueConstraint("short_name", name="uq_teams_short_name"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    short_name: Mapped[str] = mapped_column(String(12), nullable=False)
    logo_url: Mapped[str | None] = mapped_column(String(500))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Match(Base):
    __tablename__ = "matches"
    __table_args__ = (
        CheckConstraint("status IN ('scheduled', 'live', 'completed')", name="status_values"),
        CheckConstraint("home_team_id <> away_team_id", name="different_teams"),
        Index("ix_matches_status_scheduled_start", "status", "scheduled_start"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    slug: Mapped[str] = mapped_column(String(100), nullable=False, unique=True)
    home_team_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("teams.id", ondelete="RESTRICT"), nullable=False)
    away_team_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("teams.id", ondelete="RESTRICT"), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="scheduled", server_default="scheduled")
    venue: Mapped[str] = mapped_column(String(200), nullable=False)
    scheduled_start: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    current_innings_id: Mapped[UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("innings.id", use_alter=True, name="fk_matches_current_innings_id_innings"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class MatchCycle(Base):
    __tablename__ = "match_cycles"
    __table_args__ = (
        UniqueConstraint("match_id", "cycle_number", name="uq_match_cycles_match_cycle"),
        CheckConstraint("status IN ('running', 'completed')", name="status_values"),
        Index("ix_match_cycles_match_started", "match_id", "started_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    match_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("matches.id", ondelete="CASCADE"), nullable=False)
    cycle_number: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="running", server_default="running")
    result: Mapped[str | None] = mapped_column(String(300))
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class Innings(Base):
    __tablename__ = "innings"
    __table_args__ = (
        UniqueConstraint("cycle_id", "innings_number", name="uq_innings_cycle_number"),
        CheckConstraint("innings_number IN (1, 2)", name="innings_number_values"),
        CheckConstraint("status IN ('in_progress', 'completed')", name="status_values"),
        CheckConstraint("runs >= 0 AND wickets >= 0 AND legal_balls >= 0", name="nonnegative_score"),
        Index("ix_innings_match_cycle", "match_id", "cycle_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    match_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("matches.id", ondelete="CASCADE"), nullable=False)
    cycle_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("match_cycles.id", ondelete="CASCADE"), nullable=False)
    innings_number: Mapped[int] = mapped_column(Integer, nullable=False)
    batting_team_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("teams.id", ondelete="RESTRICT"), nullable=False)
    bowling_team_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("teams.id", ondelete="RESTRICT"), nullable=False)
    runs: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    wickets: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    legal_balls: Mapped[int] = mapped_column(Integer, nullable=False, default=0, server_default="0")
    overs_limit: Mapped[int] = mapped_column(Integer, nullable=False)
    target: Mapped[int | None] = mapped_column(Integer)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="in_progress", server_default="in_progress")
    batting_order: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    bowler_ids: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )


class Ball(Base):
    __tablename__ = "balls"
    __table_args__ = (
        UniqueConstraint("match_id", "seq", name="uq_balls_match_seq"),
        CheckConstraint("seq > 0", name="positive_sequence"),
        CheckConstraint("over_number > 0 AND ball_number > 0", name="positive_over_ball"),
        CheckConstraint("total_runs >= 0", name="nonnegative_total_runs"),
        Index("ix_balls_match_seq", "match_id", "seq"),
        Index("ix_balls_innings_seq", "innings_id", "seq"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid4)
    match_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("matches.id", ondelete="CASCADE"), nullable=False)
    innings_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), ForeignKey("innings.id", ondelete="CASCADE"), nullable=False)
    seq: Mapped[int] = mapped_column(BigInteger, nullable=False)
    over_number: Mapped[int] = mapped_column(Integer, nullable=False)
    ball_number: Mapped[int] = mapped_column(Integer, nullable=False)
    striker_id: Mapped[str] = mapped_column(String(100), nullable=False)
    non_striker_id: Mapped[str] = mapped_column(String(100), nullable=False)
    bowler_id: Mapped[str] = mapped_column(String(100), nullable=False)
    batter_runs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    wide_runs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    is_no_ball: Mapped[bool] = mapped_column(nullable=False, default=False)
    no_ball_runs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    completed_runs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    bye_runs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    leg_bye_runs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    extras: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    total_runs: Mapped[int] = mapped_column(Integer, nullable=False)
    wicket_type: Mapped[str | None] = mapped_column(String(24))
    dismissed_batter_id: Mapped[str | None] = mapped_column(String(100))
    is_legal: Mapped[bool] = mapped_column(nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
