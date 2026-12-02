"""moderation attempts

Revision ID: d7e2a9c4f1b3
Revises: c3d1f0a7b2e4
Create Date: 2026-12-02 12:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'd7e2a9c4f1b3'
down_revision: Union[str, None] = 'c3d1f0a7b2e4'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        'moderation_attempts',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('allowed', sa.Boolean(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index(
        'ix_moderation_attempts_user_id_created_at', 'moderation_attempts', ['user_id', 'created_at'], unique=False
    )


def downgrade() -> None:
    op.drop_index('ix_moderation_attempts_user_id_created_at', table_name='moderation_attempts')
    op.drop_table('moderation_attempts')
