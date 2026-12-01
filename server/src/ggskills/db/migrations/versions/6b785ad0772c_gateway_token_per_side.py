"""gateway token per side

Revision ID: 6b785ad0772c
Revises: a95b6051936d
Create Date: 2026-12-01 21:40:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = '6b785ad0772c'
down_revision: Union[str, None] = 'a95b6051936d'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Tokens issued before this revision were shared by both sides; they are attributed to side a so that
    # battle-wide sums (spend) stay unchanged. The default only backfills existing rows.
    op.add_column('gateway_tokens', sa.Column('side', sa.String(), server_default='a', nullable=False))
    op.alter_column('gateway_tokens', 'side', server_default=None)
    op.create_check_constraint('gateway_tokens_side_check', 'gateway_tokens', "side IN ('a', 'b')")


def downgrade() -> None:
    op.drop_constraint('gateway_tokens_side_check', 'gateway_tokens', type_='check')
    op.drop_column('gateway_tokens', 'side')
