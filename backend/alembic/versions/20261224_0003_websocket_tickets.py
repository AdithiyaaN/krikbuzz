"""Add short-lived, single-use WebSocket tickets.

Revision ID: 20261224_0003
Revises: 20261224_0002
Create Date: 2026-12-24 00:00:00
"""
from collections.abc import Sequence

from alembic import op
import sqlalchemy as sa

revision: str = "20261224_0003"
down_revision: str | None = "20261224_0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "websocket_tickets",
        sa.Column("token_hash", sa.String(length=64), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("consumed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], name="fk_websocket_tickets_user_id_users", ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("token_hash", name="pk_websocket_tickets"),
    )
    op.create_index("ix_websocket_tickets_user_id", "websocket_tickets", ["user_id"])
    op.create_index("ix_websocket_tickets_expires_at", "websocket_tickets", ["expires_at"])


def downgrade() -> None:
    op.drop_index("ix_websocket_tickets_expires_at", table_name="websocket_tickets")
    op.drop_index("ix_websocket_tickets_user_id", table_name="websocket_tickets")
    op.drop_table("websocket_tickets")
