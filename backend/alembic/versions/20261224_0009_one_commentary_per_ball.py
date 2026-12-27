"""Enforce a single commentary job/result for each persisted delivery.

Revision ID: 20261224_0009
Revises: 20261224_0008
"""

from alembic import op
import sqlalchemy as sa

revision = "20261224_0009"
down_revision = "20261224_0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    # Earlier versions could create different priority commentary types for a
    # single delivery. Keep a completed result where possible before enforcing
    # the one-row-per-ball invariant.
    connection = op.get_bind()
    connection.execute(sa.text("""
        DELETE FROM ai_commentary
        WHERE id IN (
            SELECT id FROM (
                SELECT id,
                       row_number() OVER (
                           PARTITION BY ball_id
                           ORDER BY CASE WHEN generation_status = 'completed' THEN 0 ELSE 1 END,
                                    created_at, id
                       ) AS row_number
                FROM ai_commentary
                WHERE ball_id IS NOT NULL
            ) ranked
            WHERE row_number > 1
        )
    """))
    # Previous cursors advanced over low-priority deliveries that had no job.
    # Rewind them so the scanner can backfill those balls, while its idempotent
    # existing-row check leaves completed and recovered jobs intact.
    connection.execute(sa.text("UPDATE ai_commentary_cursors SET last_ball_seq = 0"))
    connection.execute(sa.text("""
        UPDATE ai_commentary
        SET generation_status = 'pending',
            available_at = CURRENT_TIMESTAMP,
            locked_at = NULL,
            locked_by = NULL,
            last_error = 'phase_13_recovery'
        WHERE ball_id IS NOT NULL AND generation_status <> 'completed'
    """))
    with op.batch_alter_table("ai_commentary") as batch_op:
        batch_op.drop_constraint("uq_ai_commentary_ball_type", type_="unique")
        batch_op.create_unique_constraint("uq_ai_commentary_ball", ["ball_id"])


def downgrade() -> None:
    with op.batch_alter_table("ai_commentary") as batch_op:
        batch_op.drop_constraint("uq_ai_commentary_ball", type_="unique")
        batch_op.create_unique_constraint("uq_ai_commentary_ball_type", ["ball_id", "commentary_type"])
