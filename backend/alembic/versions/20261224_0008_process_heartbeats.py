"""Add lightweight liveness records for simulator and commentary worker.

Revision ID: 20261224_0008
Revises: 20261224_0007
"""

from alembic import op
import sqlalchemy as sa

revision = "20261224_0008"
down_revision = "20261224_0007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "process_heartbeats",
        sa.Column("instance_id", sa.String(length=160), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.PrimaryKeyConstraint("instance_id", name=op.f("pk_process_heartbeats")),
    )
    op.create_index(op.f("ix_process_heartbeats_role"), "process_heartbeats", ["role"], unique=False)
    op.create_index(op.f("ix_process_heartbeats_last_seen_at"), "process_heartbeats", ["last_seen_at"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_process_heartbeats_last_seen_at"), table_name="process_heartbeats")
    op.drop_index(op.f("ix_process_heartbeats_role"), table_name="process_heartbeats")
    op.drop_table("process_heartbeats")
