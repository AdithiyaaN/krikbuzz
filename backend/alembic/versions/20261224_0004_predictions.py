"""Add prediction markets and prediction records.

Revision ID: 20261224_0004
Revises: 20261224_0003
Create Date: 2026-12-24 00:00:00
"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "20261224_0004"
down_revision: str | None = "20261224_0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "prediction_markets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("match_id", sa.Uuid(), nullable=False),
        sa.Column("innings_id", sa.Uuid(), nullable=False),
        sa.Column("over_number", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=16), server_default="open", nullable=False),
        sa.Column("actual_runs", sa.Integer(), nullable=True),
        sa.Column("opened_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("over_number > 0", name="ck_prediction_markets_positive_over_number"),
        sa.CheckConstraint("status IN ('open', 'locked', 'settled')", name="ck_prediction_markets_status_values"),
        sa.CheckConstraint("actual_runs IS NULL OR actual_runs >= 0", name="ck_prediction_markets_nonnegative_actual_runs"),
        sa.CheckConstraint(
            "(status = 'settled' AND actual_runs IS NOT NULL AND settled_at IS NOT NULL) OR "
            "(status <> 'settled' AND actual_runs IS NULL AND settled_at IS NULL)",
            name="ck_prediction_markets_settlement_fields_match_status",
        ),
        sa.ForeignKeyConstraint(["match_id"], ["matches.id"], name="fk_prediction_markets_match_id_matches", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["innings_id"], ["innings.id"], name="fk_prediction_markets_innings_id_innings", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_prediction_markets"),
        sa.UniqueConstraint("match_id", "innings_id", "over_number", name="uq_prediction_market_over"),
    )
    op.create_index("ix_prediction_markets_match_status", "prediction_markets", ["match_id", "status"])

    op.create_table(
        "predictions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("market_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("match_id", sa.Uuid(), nullable=False),
        sa.Column("innings_id", sa.Uuid(), nullable=False),
        sa.Column("over_number", sa.Integer(), nullable=False),
        sa.Column("bucket", sa.String(length=8), nullable=False),
        sa.Column("settlement_status", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("result", sa.String(length=16), nullable=True),
        sa.Column("awarded_points", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("over_number > 0", name="ck_predictions_positive_over_number"),
        sa.CheckConstraint("bucket IN ('0-5', '6-10', '11+')", name="ck_predictions_bucket_values"),
        sa.CheckConstraint("settlement_status IN ('pending', 'settled')", name="ck_predictions_settlement_status_values"),
        sa.CheckConstraint("awarded_points IS NULL OR awarded_points >= 0", name="ck_predictions_nonnegative_awarded_points"),
        sa.CheckConstraint("result IS NULL OR result IN ('exact', 'adjacent', 'non_adjacent')", name="ck_predictions_result_values"),
        sa.CheckConstraint(
            "(settlement_status = 'pending' AND awarded_points IS NULL AND result IS NULL) OR "
            "(settlement_status = 'settled' AND awarded_points IS NOT NULL AND result IS NOT NULL)",
            name="ck_predictions_prediction_settlement_fields_match_status",
        ),
        sa.ForeignKeyConstraint(["market_id"], ["prediction_markets.id"], name="fk_predictions_market_id_prediction_markets", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_predictions_user_id_users", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["match_id"], ["matches.id"], name="fk_predictions_match_id_matches", ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["innings_id"], ["innings.id"], name="fk_predictions_innings_id_innings", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id", name="pk_predictions"),
        sa.UniqueConstraint("user_id", "match_id", "innings_id", "over_number", name="uq_prediction_user_match_innings_over"),
    )
    op.create_index("ix_predictions_user_settlement", "predictions", ["user_id", "settlement_status"])
    op.create_index("ix_predictions_market", "predictions", ["market_id"])


def downgrade() -> None:
    op.drop_index("ix_predictions_market", table_name="predictions")
    op.drop_index("ix_predictions_user_settlement", table_name="predictions")
    op.drop_table("predictions")
    op.drop_index("ix_prediction_markets_match_status", table_name="prediction_markets")
    op.drop_table("prediction_markets")
