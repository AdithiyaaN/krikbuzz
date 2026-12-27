"""Persist the innings-total baseline used for over settlement.

Revision ID: 20261224_0005
Revises: 20261224_0004
Create Date: 2026-12-24 00:00:00
"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "20261224_0005"
down_revision: str | None = "20261224_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "prediction_markets",
        sa.Column("opening_total_runs", sa.Integer(), nullable=True),
    )
    op.execute(
        sa.text(
            "UPDATE prediction_markets AS market "
            "SET opening_total_runs = innings.runs - COALESCE(( "
            "SELECT SUM(ball.total_runs) FROM balls AS ball "
            "WHERE ball.match_id = market.match_id "
            "AND ball.innings_id = market.innings_id "
            "AND ball.over_number = market.over_number), 0) "
            "FROM innings WHERE innings.id = market.innings_id"
        )
    )
    op.alter_column("prediction_markets", "opening_total_runs", nullable=False)
    op.create_check_constraint(
        "ck_prediction_markets_nonnegative_opening_total_runs",
        "prediction_markets",
        "opening_total_runs >= 0",
    )


def downgrade() -> None:
    op.drop_constraint(
        "ck_prediction_markets_nonnegative_opening_total_runs",
        "prediction_markets",
        type_="check",
    )
    op.drop_column("prediction_markets", "opening_total_runs")
