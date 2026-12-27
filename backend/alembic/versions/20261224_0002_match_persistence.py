"""Add persistent teams, matches, cycles, innings, and balls.

Revision ID: 20261224_0002
Revises: 20261224_0001
Create Date: 2026-12-24 00:00:00
"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "20261224_0002"
down_revision: str | None = "20261224_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "teams",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("short_name", sa.String(length=12), nullable=False),
        sa.Column("logo_url", sa.String(length=500), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("id", name="pk_teams"),
        sa.UniqueConstraint("short_name", name="uq_teams_short_name"),
    )
    op.create_table(
        "matches",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("slug", sa.String(length=100), nullable=False),
        sa.Column("home_team_id", sa.Uuid(), nullable=False),
        sa.Column("away_team_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="scheduled", nullable=False),
        sa.Column("venue", sa.String(length=200), nullable=False),
        sa.Column("scheduled_start", sa.DateTime(timezone=True), nullable=False),
        sa.Column("current_innings_id", sa.Uuid(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("status IN ('scheduled', 'live', 'completed')", name="ck_matches_status_values"),
        sa.CheckConstraint("home_team_id <> away_team_id", name="ck_matches_different_teams"),
        sa.ForeignKeyConstraint(["home_team_id"], ["teams.id"], name="fk_matches_home_team_id_teams", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["away_team_id"], ["teams.id"], name="fk_matches_away_team_id_teams", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_matches"),
        sa.UniqueConstraint("slug", name="uq_matches_slug"),
    )
    op.create_index("ix_matches_status_scheduled_start", "matches", ["status", "scheduled_start"])
    op.create_table(
        "match_cycles",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("match_id", sa.Uuid(), nullable=False),
        sa.Column("cycle_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="running", nullable=False),
        sa.Column("result", sa.String(length=300), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("status IN ('running', 'completed')", name="ck_match_cycles_status_values"),
        sa.ForeignKeyConstraint(["match_id"], ["matches.id"], name="fk_match_cycles_match_id_matches", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_match_cycles"),
        sa.UniqueConstraint("match_id", "cycle_number", name="uq_match_cycles_match_cycle"),
    )
    op.create_index("ix_match_cycles_match_started", "match_cycles", ["match_id", "started_at"])
    op.create_table(
        "innings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("match_id", sa.Uuid(), nullable=False),
        sa.Column("cycle_id", sa.Uuid(), nullable=False),
        sa.Column("innings_number", sa.Integer(), nullable=False),
        sa.Column("batting_team_id", sa.Uuid(), nullable=False),
        sa.Column("bowling_team_id", sa.Uuid(), nullable=False),
        sa.Column("runs", sa.Integer(), server_default="0", nullable=False),
        sa.Column("wickets", sa.Integer(), server_default="0", nullable=False),
        sa.Column("legal_balls", sa.Integer(), server_default="0", nullable=False),
        sa.Column("overs_limit", sa.Integer(), nullable=False),
        sa.Column("target", sa.Integer(), nullable=True),
        sa.Column("status", sa.String(length=16), server_default="in_progress", nullable=False),
        sa.Column("batting_order", sa.JSON(), nullable=False),
        sa.Column("bowler_ids", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("innings_number IN (1, 2)", name="ck_innings_innings_number_values"),
        sa.CheckConstraint("status IN ('in_progress', 'completed')", name="ck_innings_status_values"),
        sa.CheckConstraint("runs >= 0 AND wickets >= 0 AND legal_balls >= 0", name="ck_innings_nonnegative_score"),
        sa.ForeignKeyConstraint(["match_id"], ["matches.id"], name="fk_innings_match_id_matches", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["cycle_id"], ["match_cycles.id"], name="fk_innings_cycle_id_match_cycles", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["batting_team_id"], ["teams.id"], name="fk_innings_batting_team_id_teams", ondelete="RESTRICT"),
        sa.ForeignKeyConstraint(["bowling_team_id"], ["teams.id"], name="fk_innings_bowling_team_id_teams", ondelete="RESTRICT"),
        sa.PrimaryKeyConstraint("id", name="pk_innings"),
        sa.UniqueConstraint("cycle_id", "innings_number", name="uq_innings_cycle_number"),
    )
    op.create_index("ix_innings_match_cycle", "innings", ["match_id", "cycle_id"])
    op.create_foreign_key(
        "fk_matches_current_innings_id_innings",
        "matches",
        "innings",
        ["current_innings_id"],
        ["id"],
    )
    op.create_table(
        "balls",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("match_id", sa.Uuid(), nullable=False),
        sa.Column("innings_id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.BigInteger(), nullable=False),
        sa.Column("over_number", sa.Integer(), nullable=False),
        sa.Column("ball_number", sa.Integer(), nullable=False),
        sa.Column("striker_id", sa.String(length=100), nullable=False),
        sa.Column("non_striker_id", sa.String(length=100), nullable=False),
        sa.Column("bowler_id", sa.String(length=100), nullable=False),
        sa.Column("batter_runs", sa.Integer(), nullable=False),
        sa.Column("wide_runs", sa.Integer(), nullable=False),
        sa.Column("is_no_ball", sa.Boolean(), nullable=False),
        sa.Column("no_ball_runs", sa.Integer(), nullable=False),
        sa.Column("completed_runs", sa.Integer(), nullable=False),
        sa.Column("bye_runs", sa.Integer(), nullable=False),
        sa.Column("leg_bye_runs", sa.Integer(), nullable=False),
        sa.Column("extras", sa.JSON(), nullable=False),
        sa.Column("total_runs", sa.Integer(), nullable=False),
        sa.Column("wicket_type", sa.String(length=24), nullable=True),
        sa.Column("dismissed_batter_id", sa.String(length=100), nullable=True),
        sa.Column("is_legal", sa.Boolean(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("seq > 0", name="ck_balls_positive_sequence"),
        sa.CheckConstraint("over_number > 0 AND ball_number > 0", name="ck_balls_positive_over_ball"),
        sa.CheckConstraint("total_runs >= 0", name="ck_balls_nonnegative_total_runs"),
        sa.ForeignKeyConstraint(["match_id"], ["matches.id"], name="fk_balls_match_id_matches", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["innings_id"], ["innings.id"], name="fk_balls_innings_id_innings", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_balls"),
        sa.UniqueConstraint("match_id", "seq", name="uq_balls_match_seq"),
    )
    op.create_index("ix_balls_match_seq", "balls", ["match_id", "seq"])
    op.create_index("ix_balls_innings_seq", "balls", ["innings_id", "seq"])


def downgrade() -> None:
    op.drop_index("ix_balls_innings_seq", table_name="balls")
    op.drop_index("ix_balls_match_seq", table_name="balls")
    op.drop_table("balls")
    op.drop_constraint("fk_matches_current_innings_id_innings", "matches", type_="foreignkey")
    op.drop_index("ix_innings_match_cycle", table_name="innings")
    op.drop_table("innings")
    op.drop_index("ix_match_cycles_match_started", table_name="match_cycles")
    op.drop_table("match_cycles")
    op.drop_index("ix_matches_status_scheduled_start", table_name="matches")
    op.drop_table("matches")
    op.drop_table("teams")
