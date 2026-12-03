"""admins by email; per-visitor daily budget

Revision ID: d4e9b7a1c2f6
Revises: c8f2d4a6b1e3
"""

import sqlalchemy as sa
from alembic import op

revision = "d4e9b7a1c2f6"
down_revision = "c8f2d4a6b1e3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("users", sa.Column("email", sa.String(), nullable=True))
    op.add_column(
        "gateway_tokens", sa.Column("budget_limited", sa.Boolean(), server_default=sa.text("false"), nullable=False)
    )


def downgrade() -> None:
    op.drop_column("gateway_tokens", "budget_limited")
    op.drop_column("users", "email")
