"""Sign in with ChatGPT: chatgpt_connections, battles.billing, gateway_tokens.plan_limited

Revision ID: f1a7c3e9b5d2
Revises: e4b8c1d2a9f0
Create Date: 2026-12-02 18:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = 'f1a7c3e9b5d2'
down_revision: Union[str, None] = 'e4b8c1d2a9f0'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('battles', sa.Column('billing', sa.String(), server_default='corridor', nullable=False))
    op.create_check_constraint('battles_billing_check', 'battles', "billing IN ('corridor', 'chatgpt')")
    op.add_column(
        'gateway_tokens', sa.Column('plan_limited', sa.Boolean(), server_default=sa.text('false'), nullable=False)
    )
    op.create_table(
        'chatgpt_connections',
        sa.Column('user_id', sa.UUID(), nullable=False),
        sa.Column('client_id', sa.String(), nullable=False),
        sa.Column('account_id', sa.String(), nullable=False),
        sa.Column('access_token_enc', sa.LargeBinary(), nullable=False),
        sa.Column('refresh_token_enc', sa.LargeBinary(), nullable=False),
        sa.Column('id_token_enc', sa.LargeBinary(), nullable=False),
        sa.Column('scopes', postgresql.JSONB(astext_type=sa.Text()), server_default=sa.text("'[]'::jsonb"), nullable=False),
        sa.Column('expires_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('earliest_refresh_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('created_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), server_default=sa.text('now()'), nullable=False),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.PrimaryKeyConstraint('user_id'),
    )


def downgrade() -> None:
    op.drop_table('chatgpt_connections')
    op.drop_column('gateway_tokens', 'plan_limited')
    op.drop_constraint('battles_billing_check', 'battles', type_='check')
    op.drop_column('battles', 'billing')
