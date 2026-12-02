"""follow-ups: battle_followups, battle_closures, battles.sandboxes_closed_at

Revision ID: e4b8c1d2a9f0
Revises: d7e2a9c4f1b3
Create Date: 2026-12-02 15:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'e4b8c1d2a9f0'
down_revision: Union[str, None] = 'd7e2a9c4f1b3'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('battles', sa.Column('sandboxes_closed_at', sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        'battle_followups',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('battle_id', sa.UUID(), nullable=False),
        sa.Column('turn', sa.Integer(), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('status', sa.String(), server_default='queued', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("status IN ('queued', 'running', 'done')", name='battle_followups_status_check'),
        sa.ForeignKeyConstraint(['battle_id'], ['battles.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_battle_followups_battle_id', 'battle_followups', ['battle_id'], unique=False)
    op.create_index(
        'ix_battle_followups_status_created_at', 'battle_followups', ['status', 'created_at'], unique=False
    )
    op.create_table(
        'battle_closures',
        sa.Column('battle_id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['battle_id'], ['battles.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('battle_id'),
    )


def downgrade() -> None:
    op.drop_table('battle_closures')
    op.drop_index('ix_battle_followups_status_created_at', table_name='battle_followups')
    op.drop_index('ix_battle_followups_battle_id', table_name='battle_followups')
    op.drop_table('battle_followups')
    op.drop_column('battles', 'sandboxes_closed_at')
