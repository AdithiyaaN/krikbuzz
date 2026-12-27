"""Add persistent match chat and coordinated rate limit locks.

Revision ID: 20261224_0006
Revises: 20261224_0005
"""

from alembic import op
import sqlalchemy as sa

revision = "20261224_0006"
down_revision = "20261224_0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "chat_messages",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("match_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("chat_seq", sa.BigInteger(), nullable=False),
        sa.Column("content", sa.Text(), nullable=False),
        sa.Column("moderation_status", sa.String(length=16), server_default="approved", nullable=False),
        sa.Column("moderation_metadata", sa.JSON(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("chat_seq > 0", name="positive_chat_sequence"),
        sa.CheckConstraint("length(trim(content)) > 0", name="nonempty_content"),
        sa.CheckConstraint("moderation_status = 'approved'", name="approved_messages_only"),
        sa.ForeignKeyConstraint(["match_id"], ["matches.id"], ondelete="CASCADE"),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("match_id", "chat_seq", name="uq_chat_messages_match_chat_seq"),
    )
    op.create_index("ix_chat_messages_match_chat_seq", "chat_messages", ["match_id", "chat_seq"])
    op.create_index("ix_chat_messages_user_created", "chat_messages", ["user_id", "created_at"])
    op.create_table(
        "chat_rate_limit_locks",
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("user_id"),
    )


def downgrade() -> None:
    op.drop_table("chat_rate_limit_locks")
    op.drop_index("ix_chat_messages_user_created", table_name="chat_messages")
    op.drop_index("ix_chat_messages_match_chat_seq", table_name="chat_messages")
    op.drop_table("chat_messages")
