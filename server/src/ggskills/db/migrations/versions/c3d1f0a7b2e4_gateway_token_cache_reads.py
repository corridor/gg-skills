"""gateway token cache reads

Revision ID: c3d1f0a7b2e4
Revises: 6b785ad0772c
Create Date: 2026-12-02 09:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = 'c3d1f0a7b2e4'
down_revision: Union[str, None] = '6b785ad0772c'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        'gateway_tokens', sa.Column('cache_read_tokens', sa.BigInteger(), server_default='0', nullable=False)
    )


def downgrade() -> None:
    op.drop_column('gateway_tokens', 'cache_read_tokens')
