"""follow-ups: chat_followups, chat_closures, chats.sandboxes_closed_at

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
    op.add_column('chats', sa.Column('sandboxes_closed_at', sa.DateTime(timezone=True), nullable=True))
    op.create_table(
        'chat_followups',
        sa.Column('id', sa.UUID(), nullable=False),
        sa.Column('chat_id', sa.UUID(), nullable=False),
        sa.Column('turn', sa.Integer(), nullable=False),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column('status', sa.String(), server_default='queued', nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.CheckConstraint("status IN ('queued', 'running', 'done')", name='chat_followups_status_check'),
        sa.ForeignKeyConstraint(['chat_id'], ['chats.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_chat_followups_chat_id', 'chat_followups', ['chat_id'], unique=False)
    op.create_index(
        'ix_chat_followups_status_created_at', 'chat_followups', ['status', 'created_at'], unique=False
    )
    op.create_table(
        'chat_closures',
        sa.Column('chat_id', sa.UUID(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['chat_id'], ['chats.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('chat_id'),
    )


def downgrade() -> None:
    op.drop_table('chat_closures')
    op.drop_index('ix_chat_followups_status_created_at', table_name='chat_followups')
    op.drop_index('ix_chat_followups_chat_id', table_name='chat_followups')
    op.drop_table('chat_followups')
    op.drop_column('chats', 'sandboxes_closed_at')
