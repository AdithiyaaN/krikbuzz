"""Add durable AI commentary jobs and Ask Match rate limits.

Revision ID: 20261224_0007
Revises: 20261224_0006
"""

from alembic import op
import sqlalchemy as sa

revision = "20261224_0007"
down_revision = "20261224_0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_commentary",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("match_id", sa.Uuid(), nullable=False),
        sa.Column("ball_id", sa.Uuid(), nullable=True),
        sa.Column("commentary_type", sa.String(length=32), nullable=False),
        sa.Column("commentary_seq", sa.BigInteger(), nullable=True),
        sa.Column("content", sa.Text(), nullable=True),
        sa.Column("provider", sa.String(length=80), nullable=True),
        sa.Column("model", sa.String(length=160), nullable=True),
        sa.Column("generation_status", sa.String(length=16), server_default="pending", nullable=False),
        sa.Column("attempt_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("max_attempts", sa.Integer(), server_default="4", nullable=False),
        sa.Column("available_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("locked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("locked_by", sa.String(length=100), nullable=True),
        sa.Column("last_error", sa.String(length=80), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("generation_status IN ('pending', 'processing', 'completed', 'failed')", name="generation_status_values"),
        sa.CheckConstraint("attempt_count >= 0 AND max_attempts > 0", name="valid_attempt_counts"),
        sa.CheckConstraint(
            "(generation_status = 'completed' AND commentary_seq IS NOT NULL AND content IS NOT NULL) OR "
            "(generation_status <> 'completed' AND commentary_seq IS NULL AND content IS NULL)",
            name="completed_commentary_fields",
        ),
        sa.ForeignKeyConstraint(["ball_id"], ["balls.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["match_id"], ["matches.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("ball_id", "commentary_type", name="uq_ai_commentary_ball_type"),
        sa.UniqueConstraint("match_id", "commentary_seq", name="uq_ai_commentary_match_seq"),
    )
    op.create_index("ix_ai_commentary_pending", "ai_commentary", ["generation_status", "available_at", "created_at"])
    op.create_index("ix_ai_commentary_match_status", "ai_commentary", ["match_id", "generation_status"])
    op.create_table(
        "ai_commentary_cursors",
        sa.Column("match_id", sa.Uuid(), nullable=False),
        sa.Column("last_ball_seq", sa.BigInteger(), server_default="0", nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.ForeignKeyConstraint(["match_id"], ["matches.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("match_id"),
    )
    op.create_table(
        "ai_rate_limit_locks",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("window_started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("request_count", sa.Integer(), server_default="0", nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )


def downgrade() -> None:
    op.drop_table("ai_rate_limit_locks")
    op.drop_table("ai_commentary_cursors")
    op.drop_index("ix_ai_commentary_match_status", table_name="ai_commentary")
    op.drop_index("ix_ai_commentary_pending", table_name="ai_commentary")
    op.drop_table("ai_commentary")
